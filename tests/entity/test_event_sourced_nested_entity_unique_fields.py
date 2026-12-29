import pytest

from protean import Aggregate, Entity
from protean.exceptions import IncorrectUsageError
from protean.fields import field


class Account(Aggregate, event_sourced=True):
    profile: "Profile | None" = None


class Profile(Entity, part_of=Account):
    emails: list["Email"] = field(default_factory=list)


class Email(Entity, part_of=Profile):
    address: str | None = field(unique=True, max_length=50, default=None)


class TestEntityUnderEventSourcedAggregate:
    def test_nested_entity_raises_at_init(self, test_domain):
        test_domain.register(Account)
        test_domain.register(Profile)
        test_domain.register(Email)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`Email` belongs to the event-sourced aggregate `Account`" in str(
            exc.value
        )
