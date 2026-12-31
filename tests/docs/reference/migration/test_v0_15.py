import pytest

from protean import Aggregate, Domain, Event, apply
from protean.exceptions import IncorrectUsageError

pytestmark = pytest.mark.no_test_domain


def activated(domain):
    domain.init(traverse=False)
    return domain.domain_context()


def test_a_missing_apply_handler_raises_incorrect_usage_error_in_raise():
    domain = Domain(name="Banking")

    class Withdrawn(Event, part_of="Account"):
        amount: float

    domain.register(Withdrawn)

    class Deposited(Event, part_of="Account"):
        amount: float

    domain.register(Deposited)

    class Account(Aggregate, event_sourced=True):
        balance: float = 0.0

        def deposit(self, amount):
            self.raise_(Deposited(amount=amount))

        @apply
        def on_withdrawn(self, event: Withdrawn):
            self.balance -= event.amount

    domain.register(Account)

    with activated(domain):
        account = Account()
        with pytest.raises(IncorrectUsageError, match="Deposited"):
            account.deposit(10.0)
