"""A class belongs to one live domain at a time.

A second domain that registers a class the first one holds raises (#2446). A
value object outside every folder with no ``part_of`` is shared.
"""

from collections.abc import Iterator

import pytest

from protean import Aggregate, Domain, Event, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier, String
from protean.fields import ValueObject as ValueObjectField
from protean.utils.class_form import HELD_BY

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
