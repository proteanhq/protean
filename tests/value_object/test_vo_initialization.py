import pytest

from protean import Aggregate, ValueObject
from protean.exceptions import NotSupportedError, ValidationError
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField


class Email(ValueObject):
    address: String(required=True, max_length=254)


class PhoneNumber(ValueObject):
    number: String(required=True, max_length=20)
    country_code: String(max_length=5)


class TestBaseValueObjectInstantiation:
    def test_direct_instantiation_raises(self):
        with pytest.raises(NotSupportedError, match="cannot be instantiated"):
            ValueObject()


class TestRequiredValueObjectDescriptor:
    def test_required_vo_descriptor(self, test_domain):
        class Contact(Aggregate):
            name: String(required=True, max_length=100)
            email = ValueObjectField(Email, required=True)

        test_domain.register(Email)
        test_domain.register(Contact)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Contact(name="Alice")
        assert "email" in exc.value.messages

        contact = Contact(name="Alice", email=Email(address="alice@example.com"))
        assert contact.email.address == "alice@example.com"

    def test_required_vo_descriptor_inside_a_value_object(self):
        class Contact(ValueObject):
            email = ValueObjectField(Email, required=True)
            phone = ValueObjectField(PhoneNumber)

        with pytest.raises(ValidationError) as exc:
            Contact()
        assert "email" in exc.value.messages
        assert "phone" not in exc.value.messages

        contact = Contact(email=Email(address="alice@example.com"))
        assert contact.email.address == "alice@example.com"
        assert contact.phone is None


class TestValueObjectKeywordOnlyConstruction:
    def test_positional_dict_raises(self, test_domain):
        test_domain.register(PhoneNumber)
        test_domain.init(traverse=False)

        with pytest.raises(TypeError) as exc:
            PhoneNumber({"number": "555-1234", "country_code": "+1"})
        assert str(exc.value) == (
            "PhoneNumber takes keyword arguments only. "
            "Build it from a dict of values as PhoneNumber(**(template | {...}))."
        )

    def test_merged_dict_unpacked_as_keywords(self, test_domain):
        test_domain.register(PhoneNumber)
        test_domain.init(traverse=False)

        template = {"number": "555-1234", "country_code": "+1"}
        phone = PhoneNumber(**(template | {"country_code": "+44"}))
        assert phone.number == "555-1234"
        assert phone.country_code == "+44"
