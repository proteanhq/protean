"""A query with an ``@invariant`` method raises ``IncorrectUsageError``.

Invariants run only on aggregates, entities, value objects and domain
services.
"""

import pytest

from protean.core.entity import invariant
from protean.core.query import BaseQuery
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import Identifier, String
from protean.fields.validators import MinLengthValidator

from .elements import OrderSummary


class CustomerMustBeSet:
    @invariant.post
    def customer_must_be_set(self):
        if not self.customer_id:
            raise ValidationError({"customer_id": ["is required"]})


def test_a_post_invariant_on_a_decorated_query_raises(test_domain):
    test_domain.register(OrderSummary)

    with pytest.raises(
        IncorrectUsageError, match="`GetOrders`.*`customer_is_set`"
    ) as exc:

        @test_domain.query(part_of=OrderSummary)
        class GetOrders:
            customer_id = Identifier()

            @invariant.post
            def customer_is_set(self):
                if not self.customer_id:
                    raise ValidationError({"customer_id": ["is required"]})

    assert str(exc.value).startswith("Query `GetOrders` declares invariant")


def test_a_pre_invariant_on_a_decorated_query_raises(test_domain):
    test_domain.register(OrderSummary)

    with pytest.raises(IncorrectUsageError, match="`GetOrders`.*`customer_is_set`"):

        @test_domain.query(part_of=OrderSummary)
        class GetOrders:
            customer_id = Identifier()

            @invariant.pre
            def customer_is_set(self):
                pass


def test_an_invariant_inherited_from_a_mixin_raises_and_names_the_subclass():
    with pytest.raises(
        IncorrectUsageError, match="`GetOrders`.*`customer_must_be_set`"
    ):

        class GetOrders(CustomerMustBeSet, BaseQuery):
            customer_id = Identifier()


def test_an_invariant_inherited_from_a_mixin_raises_on_a_decorated_query(test_domain):
    test_domain.register(OrderSummary)

    with pytest.raises(
        IncorrectUsageError, match="`GetOrders`.*`customer_must_be_set`"
    ) as exc:

        @test_domain.query(part_of=OrderSummary)
        class GetOrders(CustomerMustBeSet):
            customer_id = Identifier()

    assert "validators=" not in str(exc.value)
    assert test_domain.registry.queries == {}


def test_a_subclassed_query_raises_at_class_definition():
    with pytest.raises(IncorrectUsageError, match="`GetOrders`.*`customer_is_set`"):

        class GetOrders(BaseQuery):
            customer_id = Identifier()

            @invariant.post
            def customer_is_set(self):
                pass


def test_the_message_leaves_out_the_command_and_event_hint():
    with pytest.raises(IncorrectUsageError) as exc:

        class GetOrders(BaseQuery):
            customer_id = Identifier()

            @invariant.post
            def customer_is_set(self):
                pass

    assert str(exc.value) == (
        "Query `GetOrders` declares invariant `customer_is_set`, but invariants "
        "run only on aggregates, entities, value objects and domain services."
    )


def test_a_query_with_a_field_validator_registers_and_validates(test_domain):
    test_domain.register(OrderSummary)

    @test_domain.query(part_of=OrderSummary)
    class GetOrders:
        status = String(validators=[MinLengthValidator(3)])

    test_domain.init(traverse=False)

    # Only the kinds that run invariants carry an ``_invariants`` registry.
    assert not hasattr(GetOrders, "_invariants")

    assert GetOrders(status="open").status == "open"

    with pytest.raises(ValidationError) as exc:
        GetOrders(status="on")

    assert exc.value.messages == {"status": ["value has less than 3 characters"]}
