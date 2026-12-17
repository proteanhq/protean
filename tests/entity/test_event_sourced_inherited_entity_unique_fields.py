import pytest

from protean import Aggregate, Entity
from protean.exceptions import IncorrectUsageError
from protean.fields import HasMany, String


class Account(Aggregate, event_sourced=True):
    emails = HasMany("Email")


class AbstractEmail(Entity, abstract=True):
    address = String(unique=True, max_length=50)


class Email(AbstractEmail, Entity, part_of=Account):
    pass


class TestEntityUnderEventSourcedAggregate:
    def test_entity_inheriting_unique_field_raises_at_init(self, test_domain):
        test_domain.register(Account)
        test_domain.register(Email)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`Email.address` declares `unique=True`" in str(exc.value)
