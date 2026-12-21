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


class Contact(Aggregate):
    name: String(required=True, max_length=100)
    email = ValueObjectField(Email, required=True)


class ContactValueObject(ValueObject):
    email = ValueObjectField(Email, required=True)
    phone = ValueObjectField(PhoneNumber)


class TestBaseValueObjectInstantiation:
    def test_direct_instantiation_raises(self):
        with pytest.raises(NotSupportedError, match="cannot be instantiated"):
            ValueObject()


class TestRequiredValueObjectDescriptor:
    def test_required_vo_descriptor(self, test_domain):
        test_domain.register(Email)
        test_domain.register(Contact)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Contact(name="Alice")
        assert "email" in exc.value.messages

        contact = Contact(name="Alice", email=Email(address="alice@example.com"))
        assert contact.email.address == "alice@example.com"

    def test_required_vo_descriptor_inside_a_value_object(self):
        with pytest.raises(ValidationError) as exc:
            ContactValueObject()
        assert "email" in exc.value.messages
        assert "phone" not in exc.value.messages

        contact = ContactValueObject(email=Email(address="alice@example.com"))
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


class Label(ValueObject):
    name: String(required=True)


class TestValueObjectFromDict:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Label)
        test_domain.register(Email)
        test_domain.register(PhoneNumber)
        test_domain.register(ContactValueObject)
        test_domain.init(traverse=False)

    def test_builds_value_object(self):
        label = Label.from_dict({"name": "a"})

        assert isinstance(label, Label)
        assert label.name == "a"

    def test_builds_nested_value_object(self):
        contact = ContactValueObject.from_dict(
            {"email": {"address": "alice@example.com"}}
        )

        assert isinstance(contact.email, Email)
        assert contact.email.address == "alice@example.com"

    def test_reports_the_constructor_errors_for_a_bad_nested_value(self):
        data = {"email": {}}

        with pytest.raises(ValidationError) as from_dict_exc:
            ContactValueObject.from_dict(data)
        with pytest.raises(ValidationError) as constructor_exc:
            ContactValueObject(email={})

        assert from_dict_exc.value.messages == constructor_exc.value.messages
        assert data == {"email": {}}

    def test_refuses_underscore_key(self):
        with pytest.raises(ValidationError) as exc:
            Label.from_dict({"name": "a", "_owner": None})

        assert list(exc.value.messages) == ["_owner"]

    def test_refuses_underscore_key_in_a_nested_value_object(self):
        with pytest.raises(ValidationError) as exc:
            ContactValueObject.from_dict(
                {"email": {"address": "alice@example.com", "_extra": 1}}
            )

        assert list(exc.value.messages) == ["email._extra"]

    @pytest.mark.parametrize("data", [[], "name", None])
    def test_refuses_input_that_is_not_a_dict(self, data):
        with pytest.raises(TypeError) as exc:
            Label.from_dict(data)

        assert str(exc.value) == (
            f"Label.from_dict() takes a dict, but received {type(data).__name__}."
        )
