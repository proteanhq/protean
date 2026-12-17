"""A projection declares exactly one identifier field.

A non-abstract projection with two fields marked ``identifier=True`` raises
``NotSupportedError`` when its class is created.
"""

import pytest

from protean import Projection
from protean.exceptions import NotSupportedError
from protean.fields import Identifier, Integer, String
from protean.utils.reflection import id_field


class CustomerKeyed(Projection):
    customer_id = Identifier(identifier=True)


class AbstractCustomerKeyed(Projection, abstract=True):
    customer_id = Identifier(identifier=True)


class ExplicitAbstractCustomerKeyed(Projection):
    customer_id = Identifier(identifier=True)


class AbstractPairKeyed(Projection, abstract=True):
    customer_id = Identifier(identifier=True)
    product_id = Identifier(identifier=True)


class PairWithOwnIdentifier(Projection):
    pair_id = Identifier(identifier=True)
    customer_id = Identifier()
    product_id = Identifier()


class PairOnAbstractBase(AbstractCustomerKeyed):
    quantity = Integer(default=0)


def test_two_identifier_fields_raise_at_class_creation(test_domain):
    with pytest.raises(NotSupportedError) as exc:

        class Pair(Projection):
            customer_id = Identifier(identifier=True)
            product_id = Identifier(identifier=True)
            quantity = Integer(default=0)

    message = (
        "Multiple identifier fields found in projection Pair: customer_id, "
        "product_id. Only one identifier field is allowed. To key a row on "
        "both values, use one identifier field built from them."
    )
    assert exc.value.args[0] == {"_projection": [message]}


def test_subclass_adding_second_identifier_raises(test_domain):
    with pytest.raises(NotSupportedError) as exc:

        class Pair(CustomerKeyed):
            product_id = Identifier(identifier=True)

    message = exc.value.args[0]["_projection"][0]
    assert "projection Pair" in message
    assert "customer_id" in message
    assert "product_id" in message


def test_one_identifier_is_unchanged(test_domain):
    test_domain.register(PairWithOwnIdentifier)

    assert id_field(PairWithOwnIdentifier).field_name == "pair_id"


def test_abstract_projection_with_two_identifier_fields_is_not_checked(
    test_domain,
):
    class Pair(Projection, abstract=True):
        customer_id = Identifier(identifier=True)
        product_id = Identifier(identifier=True)
        name = String()

    assert Pair.meta_.abstract is True


def test_subclass_of_a_registered_projection_adding_second_identifier_raises(
    test_domain,
):
    test_domain.register(CustomerKeyed)

    with pytest.raises(NotSupportedError) as exc:

        class Pair(CustomerKeyed, Projection):
            product_id = Identifier(identifier=True)

    message = exc.value.args[0]["_projection"][0]
    assert "projection Pair: customer_id, product_id." in message


def test_subclass_of_abstract_base_adding_second_identifier_raises(test_domain):
    with pytest.raises(NotSupportedError) as exc:

        class Pair(AbstractCustomerKeyed, Projection):
            product_id = Identifier(identifier=True)

    message = exc.value.args[0]["_projection"][0]
    assert "projection Pair: customer_id, product_id." in message


def test_subclass_of_abstract_base_with_two_identifiers_raises(test_domain):
    with pytest.raises(NotSupportedError) as exc:

        class Pair(AbstractPairKeyed, Projection):
            quantity = Integer(default=0)

    message = exc.value.args[0]["_projection"][0]
    assert "projection Pair: customer_id, product_id." in message


def test_subclass_of_abstract_base_with_one_identifier_registers(test_domain):
    test_domain.register(PairOnAbstractBase)

    assert id_field(PairOnAbstractBase).field_name == "customer_id"


def test_subclass_of_explicit_abstract_base_adding_second_identifier_raises(
    test_domain,
):
    """A second identifier on a subclass of a base registered with ``abstract=True`` raises."""
    test_domain.register(ExplicitAbstractCustomerKeyed, abstract=True)

    with pytest.raises(NotSupportedError) as exc:

        class Pair(ExplicitAbstractCustomerKeyed, Projection):
            product_id = Identifier(identifier=True)

    message = exc.value.args[0]["_projection"][0]
    assert "projection Pair: customer_id, product_id." in message
