import pytest

from protean import Aggregate, Command, Entity, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import auto, field
from protean.utils.reflection import declared_fields


class Money(ValueObject):
    amount: float
    currency: str = field(max_length=3, default="USD")


class Address(ValueObject):
    street: str = field(max_length=200)
    city: str = field(max_length=100)
    postal_code: str = field(max_length=20)


class User(Aggregate):
    email: str | None = None
    name: str | None = None
    account: "Account | None" = None
    addresses: list["UserAddress"] = field(default_factory=list)


class Account(Entity):
    password_hash: str | None = None


class UserAddress(Entity):
    street: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None


class Order(Aggregate):
    order_id: str = auto(identifier=True)


class PlaceOrderWithOptionalTotal(Command, part_of=Order):
    order_id: str = field(identifier=True)
    total: Money | None = None


class PlaceOrderWithRequiredTotal(Command, part_of=Order):
    order_id: str = field(identifier=True)
    total: Money


class PlaceOrderWithAddresses(Command, part_of=Order):
    order_id: str = field(identifier=True)
    total: Money
    shipping_address: Address
    billing_address: Address | None = None


class PlaceOrderWithOptionalShippingAddress(Command, part_of=Order):
    order_id: str = field(identifier=True)
    total: Money
    shipping_address: Address | None = None


class Email(ValueObject):
    address: str = field(max_length=254)


class Customer(Aggregate, event_sourced=True):
    name: str | None = field(max_length=50, default=None)


class RegisterCustomer(Command, part_of=Customer):
    name: str | None = field(max_length=50, default=None)
    email: Email


class Profile(ValueObject):
    bio: str | None = field(max_length=200, default=None)


class Profiled(Aggregate, event_sourced=True):
    name: str | None = field(max_length=50, default=None)


class CreateAccount(Command, part_of=Profiled):
    name: str | None = field(max_length=50, default=None)
    profile: Profile | None = None


def test_commands_cannot_hold_associations():
    with pytest.raises(
        IncorrectUsageError,
        match="Field `account` of `Register` names the entity `Account`. A command holds no entity or aggregate.",
    ):

        class Register(Command):
            email: str | None = None
            name: str | None = None
            account: Account | None = None


class TestCommandsWithValueObjects:
    def test_command_with_optional_vo(self, test_domain):
        test_domain.register(Order)
        test_domain.register(PlaceOrderWithOptionalTotal)
        test_domain.init(traverse=False)

        cmd = PlaceOrderWithOptionalTotal(order_id="ORD-1")
        assert cmd.total is None

        cmd = PlaceOrderWithOptionalTotal(
            order_id="ORD-1",
            total=Money(amount=99.99, currency="USD"),
        )
        assert cmd.total == Money(amount=99.99, currency="USD")
        assert cmd.total.amount == 99.99
        assert cmd.total.currency == "USD"

    def test_command_with_required_vo(self, test_domain):
        test_domain.register(Order)
        test_domain.register(PlaceOrderWithRequiredTotal)
        test_domain.init(traverse=False)

        cmd = PlaceOrderWithRequiredTotal(
            order_id="ORD-1",
            total=Money(amount=149.99),
        )
        assert cmd.total.amount == 149.99

    def test_command_with_required_vo_declared_as_annotation(self, test_domain):
        test_domain.register(Customer)
        test_domain.register(Email)
        test_domain.register(RegisterCustomer)
        test_domain.init(traverse=False)

        cmd = RegisterCustomer(name="Alice", email=Email(address="alice@example.com"))
        assert cmd.email == Email(address="alice@example.com")

    @pytest.fixture
    def create_account(self, test_domain):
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
        test_domain.register(Order)
        test_domain.register(PlaceOrderWithAddresses)
        test_domain.init(traverse=False)

        addr = Address(street="123 Main St", city="SF", postal_code="94102")
        cmd = PlaceOrderWithAddresses(
            order_id="ORD-1",
            total=Money(amount=100.0),
            shipping_address=addr,
        )
        assert cmd.shipping_address == addr
        assert cmd.billing_address is None

    def test_command_vo_serializes_to_nested_dict(self, test_domain):
        test_domain.register(Order)
        test_domain.register(PlaceOrderWithOptionalShippingAddress)
        test_domain.init(traverse=False)

        cmd = PlaceOrderWithOptionalShippingAddress(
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
        test_domain.register(Order)
        test_domain.register(PlaceOrderWithOptionalTotal)
        test_domain.init(traverse=False)

        df = declared_fields(PlaceOrderWithOptionalTotal)
        assert "total" in df
        assert "order_id" in df
        assert "total_amount" not in df
        assert "total_currency" not in df

    def test_command_vo_from_dict(self, test_domain):
        test_domain.register(Order)
        test_domain.register(PlaceOrderWithRequiredTotal)
        test_domain.init(traverse=False)

        cmd = PlaceOrderWithRequiredTotal.from_dict(
            {"order_id": "ORD-1", "total": {"amount": 75.0, "currency": "GBP"}}
        )
        assert isinstance(cmd.total, Money)
        assert cmd.total.amount == 75.0
        assert cmd.total.currency == "GBP"
