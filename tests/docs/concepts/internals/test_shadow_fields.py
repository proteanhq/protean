import pytest

from protean.exceptions import ValidationError
from protean.utils.reflection import attributes
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain

_BILLING_SHADOWS = {
    "billing_address_street",
    "billing_address_city",
    "billing_address_zip_code",
}


def _context(example):
    example.domain.init()
    return example.domain.domain_context()


def test_value_object_fields_become_shadow_fields():
    example = load_example("concepts/internals/shadow-fields/001/domain.py")
    with _context(example):
        fields = attributes(example.Customer)

        assert {name: type(field).__name__ for name, field in fields.items()} == {
            "name": "ResolvedField",
            "id": "ResolvedField",
            "billing_address_street": "_ShadowField",
            "billing_address_city": "_ShadowField",
            "billing_address_zip_code": "_ShadowField",
            "_version": "ResolvedField",
        }


def test_reference_becomes_an_id_shadow_field():
    example = load_example("concepts/internals/shadow-fields/001/domain.py")
    with _context(example):
        fields = attributes(example.LineItem)

        assert "order_id" in fields
        assert "order" not in fields


def test_a_database_model_renames_the_stored_columns():
    example = load_example("concepts/internals/shadow-fields/002/domain.py")
    with _context(example):
        assert "order_id" in attributes(example.LineItem)
        line_item_names = example.LineItemMemoryModel.stored_names()
        assert line_item_names["order_id"] == "order_number"

        assert {"billing_address_street", "billing_address_city"} <= set(
            attributes(example.Supplier)
        )
        supplier_names = example.SupplierMemoryModel.stored_names()
        assert supplier_names["billing_address__street"] == "addr_street"
        assert supplier_names["billing_address__city"] == "addr_city"

        supplier = example.Supplier(
            name="Acme",
            billing_address=example.SupplierAddress(street="1 Dock", city="Oslo"),
        )
        assert supplier.billing_address.city == "Oslo"

        # The keyword of a value object column raises with the value object
        # message. A stored name is no field, so it raises as an unknown field.
        with pytest.raises(ValidationError) as exc:
            example.Supplier(name="Acme", billing_address_street="1 Dock")
        assert exc.value.messages == {
            "billing_address_street": [
                "Pass billing_address=SupplierAddress(...) instead"
            ]
        }

        with pytest.raises(ValidationError) as exc:
            example.Supplier(name="Acme", addr_street="1 Dock")
        assert list(exc.value.messages) == ["addr_street"]
        assert exc.value.messages["addr_street"] != [
            "Pass billing_address=SupplierAddress(...) instead"
        ]


def test_shadow_fields_are_not_pydantic_fields():
    example = load_example("concepts/internals/shadow-fields/001/domain.py")
    with _context(example):
        customer = example.Customer(
            name="Alice",
            billing_address=example.Address(
                street="123 Main", city="NYC", zip_code="10001"
            ),
        )

        assert not _BILLING_SHADOWS & set(example.Customer.model_fields)
        assert not _BILLING_SHADOWS & set(customer.model_dump())
        schema = example.Customer.model_json_schema()
        assert not _BILLING_SHADOWS & set(schema["properties"])

        data = customer.to_dict()
        assert not _BILLING_SHADOWS & set(data)
        assert data["billing_address"] == {
            "street": "123 Main",
            "city": "NYC",
            "zip_code": "10001",
        }

        with pytest.raises(AttributeError):
            customer.billing_address_street


def test_value_object_column_keyword_raises():
    example = load_example("concepts/internals/shadow-fields/001/domain.py")
    with _context(example):
        with pytest.raises(ValidationError) as exc:
            example.Customer(name="Alice", billing_address_city="NYC")

    assert exc.value.messages == {
        "billing_address_city": ["Pass billing_address=Address(...) instead"]
    }


def test_reference_link_is_read_and_written_directly():
    example = load_example("concepts/internals/shadow-fields/001/domain.py")
    with _context(example):
        line_item = example.LineItem(description="Pens")
        order = example.Order(id="ord-1", items=[line_item])
        example.domain.repository_for(example.Order).add(order)
        assert line_item.order_id == "ord-1"

        line_item.order_id = "ord-2"

        assert line_item.order_id == "ord-2"
        assert line_item.state_.is_changed


def test_page_walkthrough_ends_with_the_assigned_value_object():
    # The lifecycle sections run in page order on one customer.
    example = load_example("concepts/internals/shadow-fields/001/domain.py")

    assert example.customer.billing_address == example.Address(
        street="456 Oak", city="LA", zip_code="90001"
    )
    assert example.line_item.order_id == "ord-2"
