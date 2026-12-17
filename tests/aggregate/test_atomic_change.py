import pytest

from protean import Aggregate
from protean.core.aggregate import atomic_change
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import Integer


class EmptyAggregate(Aggregate):
    pass


class AggregateWithInvariant(Aggregate):
    value1: Integer()
    value2: Integer()

    @invariant.post
    def raise_error(self):
        if self.value2 != self.value1 + 1:
            raise ValidationError({"_entity": ["Invariant error"]})


class TestAtomicChange:
    def test_atomic_change_context_manager(self, test_domain):
        test_domain.register(EmptyAggregate)
        test_domain.init(traverse=False)

        aggregate = EmptyAggregate()

        with atomic_change(aggregate):
            assert aggregate._disable_invariant_checks is True

        assert aggregate._disable_invariant_checks is False

    def test_validation_is_not_triggered_within_context_manager(self, test_domain):
        test_domain.register(AggregateWithInvariant)
        test_domain.init(traverse=False)

        aggregate = AggregateWithInvariant(value1=1, value2=2)

        # This raises an error because of the invariant
        with pytest.raises(ValidationError):
            aggregate.value1 = 2
            aggregate.value2 = 3

        # This should not raise an error because of the context manager
        with atomic_change(aggregate):
            aggregate.value1 = 2
            aggregate.value2 = 3
