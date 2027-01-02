import pytest

from protean import Projection, ValueObject
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.fields.embedded import embedded_value_object_cls
from protean.utils.globals import current_domain
from protean.utils.reflection import (
    _FIELDS,
    attributes,
    value_object_fields,
)


class Address(ValueObject):
    street: str = field(default="", min_length=0)
    city: str = field(default="", min_length=0)
    zip_code: str = field(default="", min_length=0)


class CustomerView(Projection):
    customer_id: str = field(identifier=True, max_length=50)
    name: str = field(default="", min_length=0)
    billing_address: Address | None = None


class CustomerViewAnnotation(Projection):
    customer_id: str = auto(identifier=True)
    name: str | None = None
    shipping_address: Address | None = None


class CustomerViewMultiVO(Projection):
    customer_id: str = field(identifier=True, max_length=50)
    name: str = field(default="", min_length=0)
    billing_address: Address | None = None
    shipping_address: Address | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Address)
    test_domain.register(CustomerView)
    test_domain.register(CustomerViewAnnotation)
    test_domain.register(CustomerViewMultiVO)
    test_domain.init(traverse=False)


class TestVOFieldsStructure:
    def test_vo_in_container_fields(self):
        cf = getattr(CustomerView, _FIELDS, {})
        assert "billing_address" in cf
        assert embedded_value_object_cls(cf["billing_address"]) is Address

    def test_pydantic_fields_coexist_with_vo(self):
        cf = getattr(CustomerView, _FIELDS, {})
        assert "customer_id" in cf
        assert "name" in cf
        assert "billing_address" in cf

    def test_value_object_fields_utility(self):
        vof = value_object_fields(CustomerView)
        assert "billing_address" in vof
        assert embedded_value_object_cls(vof["billing_address"]) is Address

    def test_shadow_fields_in_attributes(self):
        attr = attributes(CustomerView)
        assert "billing_address_street" in attr
        assert "billing_address_city" in attr
        assert "billing_address_zip_code" in attr

    def test_annotation_style_vo_in_container_fields(self):
        cf = getattr(CustomerViewAnnotation, _FIELDS, {})
        assert "shipping_address" in cf
        assert embedded_value_object_cls(cf["shipping_address"]) is Address

    def test_annotation_style_shadow_fields(self):
        attr = attributes(CustomerViewAnnotation)
        assert "shipping_address_street" in attr
        assert "shipping_address_city" in attr
        assert "shipping_address_zip_code" in attr

    def test_multiple_vo_fields(self):
        cf = getattr(CustomerViewMultiVO, _FIELDS, {})
        assert "billing_address" in cf
        assert "shipping_address" in cf
        assert embedded_value_object_cls(cf["billing_address"]) is Address
        assert embedded_value_object_cls(cf["shipping_address"]) is Address

    def test_multiple_vo_shadow_fields_distinct(self):
        attr = attributes(CustomerViewMultiVO)
        assert "billing_address_street" in attr
        assert "shipping_address_street" in attr
        assert "billing_address_city" in attr
        assert "shipping_address_city" in attr


class TestVOInitialization:
    def test_init_with_vo_instance(self):
        addr = Address(street="123 Main St", city="Springfield", zip_code="62704")
        view = CustomerView(customer_id="C1", name="Alice", billing_address=addr)
        assert view.billing_address is not None
        assert view.billing_address.street == "123 Main St"
        assert view.billing_address.city == "Springfield"
        assert view.billing_address.zip_code == "62704"

    def test_init_with_flattened_keywords_raises(self):
        with pytest.raises(ValidationError) as exc:
            CustomerView(
                customer_id="C1",
                name="Alice",
                billing_address_street="123 Main St",
                billing_address_city="Springfield",
            )

        message = ["Pass billing_address=Address(...) instead"]
        assert exc.value.messages == {
            "billing_address_street": message,
            "billing_address_city": message,
        }

    def test_none_vo_by_default(self):
        view = CustomerView(customer_id="C1", name="Bob")
        assert view.billing_address is None

    def test_flattened_names_are_not_attributes(self):
        addr = Address(street="123 Main St", city="Springfield", zip_code="62704")
        view = CustomerView(customer_id="C1", name="Alice", billing_address=addr)

        assert "billing_address_street" not in view.__dict__
        with pytest.raises(AttributeError):
            view.billing_address_street

    def test_assigning_a_flattened_name_raises(self):
        addr = Address(street="123 Main St", city="Springfield", zip_code="62704")
        view = CustomerView(customer_id="C1", name="Alice", billing_address=addr)
        current_domain.repository_for(type(view)).add(view)

        with pytest.raises(ValidationError) as exc:
            view.billing_address_city = "Shelbyville"

        assert exc.value.messages == {
            "billing_address_city": ["Pass billing_address=Address(...) instead"]
        }
        assert view.billing_address == addr
        assert not view._state.is_changed

    def test_keywords_with_vo_instance(self):
        addr = Address(street="123 Main St", city="Springfield", zip_code="62704")
        view = CustomerView(customer_id="C1", name="Alice", billing_address=addr)
        assert view.billing_address is not None
        assert view.billing_address.street == "123 Main St"

    def test_annotation_style_init_with_vo(self):
        addr = Address(street="456 Elm Ave", city="Shelbyville", zip_code="62705")
        view = CustomerViewAnnotation(
            customer_id="C1", name="Alice", shipping_address=addr
        )
        assert view.shipping_address.street == "456 Elm Ave"

    def test_annotation_style_init_with_flattened_keyword_raises(self):
        with pytest.raises(ValidationError) as exc:
            CustomerViewAnnotation(
                customer_id="C1", name="Alice", shipping_address_street="456 Elm Ave"
            )

        assert exc.value.messages == {
            "shipping_address_street": ["Pass shipping_address=Address(...) instead"]
        }


class TestVOMutation:
    def test_replace_vo(self):
        addr1 = Address(street="123 Main St", city="Springfield", zip_code="62704")
        view = CustomerView(customer_id="C1", name="Alice", billing_address=addr1)

        addr2 = Address(street="456 Elm Ave", city="Shelbyville", zip_code="62705")
        view.billing_address = addr2
        assert view.billing_address == addr2

    def test_set_vo_to_none(self):
        addr = Address(street="123 Main St", city="Springfield", zip_code="62704")
        view = CustomerView(customer_id="C1", name="Alice", billing_address=addr)
        view.billing_address = None
        assert view.billing_address is None

    def test_vo_mutation_marks_changed(self):
        view = CustomerView(customer_id="C1", name="Alice")
        current_domain.repository_for(type(view)).add(view)
        assert not view._state.is_changed

        view.billing_address = Address(street="789 Oak Ln")
        assert view._state.is_changed


class TestVOSerialization:
    def test_to_dict_includes_vo(self):
        addr = Address(street="123 Main St", city="Springfield", zip_code="62704")
        view = CustomerView(customer_id="C1", name="Alice", billing_address=addr)
        d = view.to_dict()
        assert "billing_address" in d
        assert d["billing_address"]["street"] == "123 Main St"
        assert d["billing_address"]["city"] == "Springfield"
        assert d["billing_address"]["zip_code"] == "62704"

    def test_to_dict_none_vo(self):
        view = CustomerView(customer_id="C1", name="Bob")
        d = view.to_dict()
        assert d["billing_address"] is None

    def test_to_dict_regular_fields_unaffected(self):
        addr = Address(street="123 Main St", city="Springfield", zip_code="62704")
        view = CustomerView(customer_id="C1", name="Alice", billing_address=addr)
        d = view.to_dict()
        assert d["customer_id"] == "C1"
        assert d["name"] == "Alice"

    def test_to_dict_with_multiple_vos(self):
        addr1 = Address(street="123 Main St", city="Springfield", zip_code="62704")
        addr2 = Address(street="456 Elm Ave", city="Shelbyville", zip_code="62705")
        view = CustomerViewMultiVO(
            customer_id="C1",
            name="Alice",
            billing_address=addr1,
            shipping_address=addr2,
        )
        d = view.to_dict()
        assert d["billing_address"]["street"] == "123 Main St"
        assert d["shipping_address"]["street"] == "456 Elm Ave"


class TestProjectionBuiltWithModelConstruct:
    def test_model_construct_leaves_the_vo_unset(self):
        """``model_construct`` skips ``__init__``."""
        view = CustomerView.model_construct(customer_id="C1", name="Alice")
        assert view.billing_address is None


class TestIdentifierReassignment:
    def test_setting_identifier_to_same_value_is_allowed(self):
        view = CustomerView(customer_id="C1", name="Alice")
        view.customer_id = "C1"
        assert view.customer_id == "C1"


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestVOPersistence:
    def test_persist_and_retrieve_with_vo(self, test_domain):
        addr = Address(street="123 Main St", city="Springfield", zip_code="62704")
        view = CustomerView(customer_id="C1", name="Alice", billing_address=addr)
        test_domain.repository_for(CustomerView).add(view)

        refreshed = test_domain.repository_for(CustomerView).get("C1")
        assert refreshed.billing_address is not None
        assert refreshed.billing_address.street == "123 Main St"
        assert refreshed.billing_address.city == "Springfield"
        assert refreshed.billing_address.zip_code == "62704"

    def test_persist_and_retrieve_without_vo(self, test_domain):
        view = CustomerView(customer_id="C2", name="Bob")
        test_domain.repository_for(CustomerView).add(view)

        refreshed = test_domain.repository_for(CustomerView).get("C2")
        assert refreshed.billing_address is None

    def test_persist_and_retrieve_all_default_vo(self, test_domain):
        # This VO is falsy, because each field holds the empty-string default.
        addr = Address(street="", city="", zip_code="")
        view = CustomerView(customer_id="C3", name="Carol", billing_address=addr)
        test_domain.repository_for(CustomerView).add(view)

        refreshed = test_domain.repository_for(CustomerView).get("C3")
        assert refreshed.billing_address is not None
        assert refreshed.billing_address == Address(street="", city="", zip_code="")

    def test_update_vo_and_retrieve(self, test_domain):
        addr = Address(street="123 Main St", city="Springfield", zip_code="62704")
        view = CustomerView(customer_id="C1", name="Alice", billing_address=addr)
        test_domain.repository_for(CustomerView).add(view)

        view.billing_address = Address(
            street="456 Elm Ave", city="Shelbyville", zip_code="62705"
        )
        test_domain.repository_for(CustomerView).add(view)

        refreshed = test_domain.repository_for(CustomerView).get("C1")
        assert refreshed.billing_address.street == "456 Elm Ave"
        assert refreshed.billing_address.city == "Shelbyville"

    def test_filter_on_a_path_into_a_value_object(self, test_domain):
        addr1 = Address(street="123 Main St", city="Springfield", zip_code="62704")
        addr2 = Address(street="456 Elm Ave", city="Shelbyville", zip_code="62705")
        test_domain.repository_for(CustomerView).add(
            CustomerView(customer_id="C1", name="Alice", billing_address=addr1)
        )
        test_domain.repository_for(CustomerView).add(
            CustomerView(customer_id="C2", name="Bob", billing_address=addr2)
        )

        results = (
            test_domain.repository_for(CustomerView)
            .query.filter(billing_address__city="Springfield")
            .all()
        )
        assert len(results) == 1
        assert results.first.customer_id == "C1"

    def test_persist_multiple_vos(self, test_domain):
        addr1 = Address(street="123 Main St", city="Springfield", zip_code="62704")
        addr2 = Address(street="456 Elm Ave", city="Shelbyville", zip_code="62705")
        view = CustomerViewMultiVO(
            customer_id="C1",
            name="Alice",
            billing_address=addr1,
            shipping_address=addr2,
        )
        test_domain.repository_for(CustomerViewMultiVO).add(view)

        refreshed = test_domain.repository_for(CustomerViewMultiVO).get("C1")
        assert refreshed.billing_address.street == "123 Main St"
        assert refreshed.shipping_address.street == "456 Elm Ave"
