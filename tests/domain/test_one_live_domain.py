"""A class belongs to one live domain at a time.

A second domain that registers a class the first one holds raises (#2446). A
value object outside every folder with no ``part_of`` is shared.
"""

from collections.abc import Iterator

import pytest

from protean import Aggregate, Domain, Event, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import Dict, Identifier, List, String, ValueObjectList
from protean.fields import ValueObject as ValueObjectField
from protean.utils.class_form import HELD_BY
from protean.utils.reflection import attributes, declared_fields

pytestmark = pytest.mark.no_test_domain


class Address(ValueObject):
    city = String()


class Customer(Aggregate):
    name = String()
    address = ValueObjectField(Address)


class Renamed(Event, part_of=Customer):
    customer_id = Identifier()
    name = String()


@pytest.fixture
def alpha() -> Iterator[Domain]:
    domain = Domain(name="Alpha")
    yield domain
    domain.close()


@pytest.fixture
def beta() -> Iterator[Domain]:
    domain = Domain(name="Beta")
    yield domain
    domain.close()


class TestASecondLiveDomain:
    def test_registering_a_held_class_raises_and_names_the_holder(
        self, alpha: Domain, beta: Domain
    ) -> None:
        alpha.register(Customer)
        alpha.init(traverse=False)

        with pytest.raises(IncorrectUsageError) as exc:
            beta.register(Customer)

        assert exc.value.args[0] == (
            "`Customer` is registered in domain `Alpha`, so domain `Beta` cannot "
            "register it. A class belongs to one live domain at a time. Close "
            "domain `Alpha` first."
        )
        assert Customer.__dict__[HELD_BY] is alpha

    def test_the_raise_comes_before_init(self, alpha: Domain, beta: Domain) -> None:
        alpha.register(Customer)

        with pytest.raises(IncorrectUsageError, match="domain `Alpha`"):
            beta.register(Customer)

    def test_a_closed_holder_lets_another_domain_register(
        self, alpha: Domain, beta: Domain
    ) -> None:
        alpha.register(Customer)
        alpha.init(traverse=False)
        alpha.close()

        beta.register(Customer)

        assert Customer.__dict__[HELD_BY] is beta


class TestTheSameDomain:
    def test_registering_a_class_twice_raises_nothing(self, alpha: Domain) -> None:
        alpha.register(Customer)
        alpha.register(Customer)
        alpha.init(traverse=False)

        assert Customer.__dict__[HELD_BY] is alpha


class TestASharedValueObject:
    def test_two_live_domains_use_it_and_save_their_aggregates(
        self, alpha: Domain, beta: Domain
    ) -> None:
        class Shopper(Aggregate):
            address = ValueObjectField(Address)

        class Seller(Aggregate):
            address = ValueObjectField(Address)

        alpha.register(Address)
        alpha.register(Shopper)
        alpha.init(traverse=False)
        beta.register(Address)
        beta.register(Seller)
        beta.init(traverse=False)

        with alpha.domain_context():
            shopper = Shopper(address=Address(city="Pune"))
            alpha.repository_for(Shopper).add(shopper)
            assert alpha.repository_for(Shopper).get(shopper.id).address == Address(
                city="Pune"
            )
        with beta.domain_context():
            seller = Seller(address=Address(city="Goa"))
            beta.repository_for(Seller).add(seller)
            assert beta.repository_for(Seller).get(seller.id).address == Address(
                city="Goa"
            )

    def test_a_value_object_with_part_of_stays_with_its_holder(
        self, alpha: Domain, beta: Domain
    ) -> None:
        class Badge(ValueObject, part_of=Customer):
            label = String()

        alpha.register(Customer)
        alpha.register(Badge)

        with pytest.raises(IncorrectUsageError, match="registered in domain `Alpha`"):
            beta.register(Badge)

    def test_a_part_of_option_raises_while_another_domain_shares_it(
        self, alpha: Domain, beta: Domain
    ) -> None:
        beta.register(Address)
        beta.init(traverse=False)
        alpha.register(Customer)

        with pytest.raises(IncorrectUsageError, match="registered in domain `Beta`"):
            alpha.register(Address, part_of=Customer)

        assert Address.meta_.part_of is None
        assert Address.__dict__[HELD_BY] is beta

    def test_a_part_of_option_raises_in_the_holder_while_another_domain_shares_it(
        self, alpha: Domain, beta: Domain
    ) -> None:
        alpha.register(Address)
        beta.register(Address)
        beta.register(Customer)
        assert Address.__dict__[HELD_BY] is beta

        with pytest.raises(IncorrectUsageError, match="registered in domain `Alpha`"):
            beta.register(Address, part_of=Customer)

        assert Address.meta_.part_of is None

    def test_the_holder_closing_hands_it_to_the_other_sharer(
        self, alpha: Domain, beta: Domain
    ) -> None:
        class Shopper(Aggregate):
            address = ValueObjectField(Address)

        class Seller(Aggregate):
            address = ValueObjectField(Address)

        alpha.register(Address)
        alpha.register(Shopper)
        alpha.init(traverse=False)
        beta.register(Address)
        beta.register(Seller)
        beta.init(traverse=False)
        assert Address.__dict__[HELD_BY] is beta

        beta.close()

        assert Address.__dict__[HELD_BY] is alpha
        with alpha.domain_context():
            shopper = Shopper(address=Address(city="Goa"))
            alpha.repository_for(Shopper).add(shopper)
            assert alpha.repository_for(Shopper).get(shopper.id).address == Address(
                city="Goa"
            )

        alpha.close()

        assert HELD_BY not in Address.__dict__
        assert list(declared_fields(Address)) == ["city"]


class TestAClosedDomain:
    def test_a_registration_holds_its_classes_again(
        self, alpha: Domain, beta: Domain
    ) -> None:
        alpha.register(Customer)
        alpha.init(traverse=False)
        alpha.close()

        alpha.register(Renamed)

        assert Customer.__dict__[HELD_BY] is alpha
        assert Renamed.__dict__[HELD_BY] is alpha
        with pytest.raises(IncorrectUsageError, match="registered in domain `Alpha`"):
            beta.register(Customer)

    def test_a_registration_raises_when_another_domain_took_a_class(
        self, alpha: Domain, beta: Domain
    ) -> None:
        alpha.register(Customer)
        alpha.init(traverse=False)
        alpha.close()
        beta.register(Customer)

        with pytest.raises(IncorrectUsageError, match="registered in domain `Beta`"):
            alpha.register(Renamed)

        assert alpha._closed
        assert HELD_BY not in Renamed.__dict__

    def test_a_check_raises_when_another_domain_took_a_class(
        self, alpha: Domain, beta: Domain
    ) -> None:
        alpha.register(Customer)
        alpha.register(Renamed)
        alpha.init(traverse=False)
        alpha.close()
        beta.register(Customer)
        beta.register(Renamed)
        beta.init(traverse=False)

        with pytest.raises(IncorrectUsageError, match="registered in domain `Beta`"):
            alpha.check(traverse=False)

        assert Renamed.__type__ == "Beta.Renamed.v1"
        assert Customer.__dict__[HELD_BY] is beta


class TestASubclassInAnotherDomain:
    def test_closing_the_base_s_domain_keeps_the_shared_field(
        self, alpha: Domain, beta: Domain
    ) -> None:
        class Money(ValueObject):
            amount = String()

        class Order(Aggregate):
            total = ValueObjectField("Money")

        class BigOrder(Order):
            pass

        assert declared_fields(BigOrder)["total"] is declared_fields(Order)["total"]
        alpha.register(Order)
        alpha.register(Money)
        alpha.init(traverse=False)
        beta.register(BigOrder)
        beta.register(Money)
        beta.init(traverse=False)

        alpha.close()

        assert declared_fields(BigOrder)["total"].value_object_cls is Money
        with beta.domain_context():
            order = BigOrder(total=Money(amount="10"))
        assert order.total == Money(amount="10")

    @pytest.mark.parametrize("first", ["alpha", "beta"])
    def test_the_last_close_gives_the_shared_field_its_declared_target(
        self, first: str
    ) -> None:
        class Money(ValueObject):
            amount = String()

        class Order(Aggregate):
            total = ValueObjectField("Money")

        class BigOrder(Order):
            pass

        alpha = Domain(name="Alpha")
        alpha.register(Order)
        alpha.register(Money)
        alpha.init(traverse=False)
        beta = Domain(name="Beta")
        beta.register(BigOrder)
        domains = [alpha, beta] if first == "alpha" else [beta, alpha]

        for domain in domains:
            domain.close()

        assert declared_fields(Order)["total"].value_object_cls == "Money"
        gamma = Domain(name="Gamma")
        try:
            gamma_money = _value_object_named("Money", "amount")
            gamma.register(Order)
            gamma.register(gamma_money)
            gamma.init(traverse=False)
            with gamma.domain_context():
                order = Order(total=gamma_money(amount="10"))
            assert type(order.total) is gamma_money
        finally:
            gamma.close()


class TestAValueObjectField:
    def test_the_next_domain_builds_its_own_attributes(
        self, alpha: Domain, beta: Domain
    ) -> None:
        class Account(Aggregate):
            address = ValueObjectField("Address")

        def address_with_city() -> type:
            class Address(ValueObject, part_of=Account):
                city = String()

            return Address

        def address_with_street() -> type:
            class Address(ValueObject, part_of=Account):
                street = String()

            return Address

        alpha.register(Account)
        alpha.register(address_with_city())
        alpha.init(traverse=False)
        assert "address_city" in attributes(Account)
        alpha.close()

        beta.register(Account)
        beta.register(address_with_street())
        beta.init(traverse=False)

        assert "address_street" in attributes(Account)
        assert "address_city" not in attributes(Account)

    def test_the_next_domain_resolves_container_values_to_its_own_class(
        self, alpha: Domain, beta: Domain
    ) -> None:
        class Book(Aggregate):
            places = List(content_type=ValueObjectField("Place"))
            by_label = Dict(value_type=ValueObjectField("Place"))
            history = ValueObjectList(content_type=ValueObjectField("Place"))

        for domain in (alpha, beta):
            place = _value_object_named("Place", "city")
            domain.register(Book)
            domain.register(place)
            domain.init(traverse=False)
            with domain.domain_context():
                book = Book(
                    places=[place(city="Pune")],
                    by_label={"home": place(city="Goa")},
                    history=[place(city="Agra")],
                )
            assert type(book.places[0]) is place
            assert type(book.by_label["home"]) is place
            assert type(book.history[0]) is place
            domain.close()


def _value_object_named(name: str, field_name: str) -> type:
    """Return a new value object class called *name* with one string field."""
    return type(name, (ValueObject,), {field_name: String()})
