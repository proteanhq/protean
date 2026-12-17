import pytest

from protean import Aggregate, Command, Entity, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import Float, HasMany, HasOne, Identifier, String
from protean.fields import ValueObject as ValueObjectField
from protean.utils.reflection import declared_fields


class Money(ValueObject):
    amount: Float(required=True)
    currency: String(max_length=3, default="USD")


class Address(ValueObject):
    street: String(required=True, max_length=200)
    city: String(required=True, max_length=100)
    postal_code: String(required=True, max_length=20)


class User(Aggregate):
    email: String()
    name: String()
    account = HasOne("Account")
    addresses = HasMany("UserAddress")


class Account(Entity):
    password_hash: String()


class UserAddress(Entity):
    street: String()
    city: String()
    state: String()
    postal_code: String()


def test_commands_cannot_hold_associations():
    with pytest.raises(
        IncorrectUsageError,
        match="Commands and Events can only contain basic field types",
    ):

        class Register(Command):
            email: String()
            name: String()
            account = HasOne(Account)


class TestCommandsWithValueObjects:
    def test_command_with_optional_vo(self, test_domain):
        class Order(Aggregate):
            order_id: Identifier(identifier=True)

        class PlaceOrder(Command, part_of=Order):
            order_id: Identifier(identifier=True)
            total = ValueObjectField(Money)

        test_domain.register(Order)
        test_domain.register(PlaceOrder)
        test_domain.init(traverse=False)

        cmd = PlaceOrder(order_id="ORD-1")
        assert cmd.total is None

        cmd = PlaceOrder(
            order_id="ORD-1",
            total=Money(amount=99.99, currency="USD"),
        )
        assert cmd.total == Money(amount=99.99, currency="USD")
        assert cmd.total.amount == 99.99
        assert cmd.total.currency == "USD"

    def test_command_with_required_vo(self, test_domain):
        class Order(Aggregate):
            order_id: Identifier(identifier=True)

        class PlaceOrder(Command, part_of=Order):
            order_id: Identifier(identifier=True)
            total = ValueObjectField(Money, required=True)

        test_domain.register(Order)
        test_domain.register(PlaceOrder)
        test_domain.init(traverse=False)

        cmd = PlaceOrder(
            order_id="ORD-1",
            total=Money(amount=149.99),
        )
        assert cmd.total.amount == 149.99

    def test_command_with_required_vo_declared_as_annotation(self, test_domain):
        class Email(ValueObject):
            address: String(max_length=254, required=True)

        class Customer(Aggregate, event_sourced=True):
            name: String(max_length=50)

        class RegisterCustomer(Command, part_of=Customer):
            name: String(max_length=50)
            email: ValueObjectField(Email, required=True)

        test_domain.register(Customer)
        test_domain.register(Email)
        test_domain.register(RegisterCustomer)
        test_domain.init(traverse=False)

        cmd = RegisterCustomer(name="Alice", email=Email(address="alice@example.com"))
        assert cmd.email == Email(address="alice@example.com")

    @pytest.fixture
    def create_account(self, test_domain):
        class Profile(ValueObject):
            bio: String(max_length=200)

        class Profiled(Aggregate, event_sourced=True):
            name: String(max_length=50)

        class CreateAccount(Command, part_of=Profiled):
            name: String(max_length=50)
            profile: ValueObjectField(Profile)

        test_domain.register(Profiled)
        test_domain.register(Profile)
        test_domain.register(CreateAccount)
        test_domain.init(traverse=False)
        return CreateAccount, Profile

    def test_optional_vo_declared_as_annotation_defaults_to_none(self, create_account):
        CreateAccount, _ = create_account

        assert CreateAccount(name="Bob").profile is None

    def test_optional_vo_declared_as_annotation_holds_a_value(self, create_account):
        CreateAccount, Profile = create_account

        cmd = CreateAccount(name="Carol", profile=Profile(bio="Hello"))
        assert cmd.profile == Profile(bio="Hello")

    def test_command_with_multiple_vos(self, test_domain):
        class Order(Aggregate):
            order_id: Identifier(identifier=True)

        class PlaceOrder(Command, part_of=Order):
            order_id: Identifier(identifier=True)
            total = ValueObjectField(Money, required=True)
            shipping_address = ValueObjectField(Address, required=True)
            billing_address = ValueObjectField(Address)

        test_domain.register(Order)
        test_domain.register(PlaceOrder)
        test_domain.init(traverse=False)

        addr = Address(street="123 Main St", city="SF", postal_code="94102")
        cmd = PlaceOrder(
            order_id="ORD-1",
            total=Money(amount=100.0),
            shipping_address=addr,
        )
        assert cmd.shipping_address == addr
        assert cmd.billing_address is None

    def test_command_vo_serializes_to_nested_dict(self, test_domain):
        class Order(Aggregate):
            order_id: Identifier(identifier=True)

        class PlaceOrder(Command, part_of=Order):
            order_id: Identifier(identifier=True)
            total = ValueObjectField(Money, required=True)
            shipping_address = ValueObjectField(Address)

        test_domain.register(Order)
        test_domain.register(PlaceOrder)
        test_domain.init(traverse=False)

        cmd = PlaceOrder(
            order_id="ORD-1",
            total=Money(amount=50.0, currency="EUR"),
            shipping_address=Address(
                street="456 Elm St", city="NYC", postal_code="10001"
            ),
        )
        d = cmd.to_dict()
        assert d["total"] == {"amount": 50.0, "currency": "EUR"}
        assert d["shipping_address"] == {
            "street": "456 Elm St",
            "city": "NYC",
            "postal_code": "10001",
        }

    def test_command_vo_has_no_shadow_fields(self, test_domain):
        class Order(Aggregate):
            order_id: Identifier(identifier=True)

        class PlaceOrder(Command, part_of=Order):
            order_id: Identifier(identifier=True)
            total = ValueObjectField(Money)

        test_domain.register(Order)
        test_domain.register(PlaceOrder)
        test_domain.init(traverse=False)

        df = declared_fields(PlaceOrder)
        assert "total" in df
        assert "order_id" in df
        assert "total_amount" not in df
        assert "total_currency" not in df

    def test_command_vo_from_dict(self, test_domain):
        class Order(Aggregate):
            order_id: Identifier(identifier=True)

        class PlaceOrder(Command, part_of=Order):
            order_id: Identifier(identifier=True)
            total = ValueObjectField(Money, required=True)

        test_domain.register(Order)
        test_domain.register(PlaceOrder)
        test_domain.init(traverse=False)

        cmd = PlaceOrder(
            order_id="ORD-1",
            total={"amount": 75.0, "currency": "GBP"},
        )
        assert isinstance(cmd.total, Money)
        assert cmd.total.amount == 75.0
        assert cmd.total.currency == "GBP"
