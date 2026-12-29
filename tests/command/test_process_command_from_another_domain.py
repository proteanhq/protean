import pytest

from protean import Aggregate, Command
from protean.domain import Domain
from protean.exceptions import IncorrectUsageError
from protean.fields import auto, field


class Account(Aggregate):
    account_id: str = auto(identifier=True)
    name: str | None = None


class OpenAccount(Command, part_of=Account):
    account_id: str = field(identifier=True)
    name: str | None = None


def test_processing_a_command_registered_in_another_domain_raises(test_domain):
    test_domain.register(Account)
    test_domain.register(OpenAccount)
    test_domain.init(traverse=False)

    command = OpenAccount(account_id="1", name="Savings")

    other_domain = Domain(name="Other")
    other_domain.init(traverse=False)

    with other_domain.domain_context():
        with pytest.raises(IncorrectUsageError) as exc:
            other_domain.process(command)

    assert str(exc.value) == "Element OpenAccount is not registered in domain Other"
