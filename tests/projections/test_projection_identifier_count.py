"""A projection declares exactly one identifier field.

A non-abstract projection with two fields marked ``identifier=True`` raises
``NotSupportedError`` when its class is created.
"""

import pytest

from protean import Projection
from protean.exceptions import NotSupportedError
from protean.fields import Identifier, Integer, String
from protean.utils.reflection import id_field


def test_two_identifier_fields_raise_at_class_creation(test_domain):
    with pytest.raises(NotSupportedError) as exc:

        class Pair(Projection):
            customer_id = Identifier(identifier=True)
            product_id = Identifier(identifier=True)
            quantity = Integer(default=0)

        test_domain.register(Pair)

    message = (
        "Multiple identifier fields found in projection Pair: customer_id, "
        "product_id. Only one identifier field is allowed. To key a row on "
        "both values, use one identifier field built from them."
    )
    assert exc.value.args[0] == {"_projection": [message]}


def test_subclass_adding_second_identifier_raises(test_domain):
    class Base(Projection):
        customer_id = Identifier(identifier=True)

    with pytest.raises(NotSupportedError) as exc:

        class Pair(Base):
            product_id = Identifier(identifier=True)

    message = exc.value.args[0]["_projection"][0]
    assert "projection Pair" in message
    assert "customer_id" in message
    assert "product_id" in message


def test_one_identifier_is_unchanged(test_domain):
    class Pair(Projection):
        pair_id = Identifier(identifier=True)
        customer_id = Identifier()
        product_id = Identifier()

    test_domain.register(Pair)

    assert id_field(Pair).field_name == "pair_id"


def test_abstract_projection_with_two_identifier_fields_is_not_checked(
    test_domain,
):
    class Pair(Projection, abstract=True):
        customer_id = Identifier(identifier=True)
        product_id = Identifier(identifier=True)
        name = String()

    assert Pair.meta_.abstract is True


def test_decorated_subclass_adding_second_identifier_raises(test_domain):
    class Base(Projection):
        customer_id = Identifier(identifier=True)

    test_domain.register(Base)

    with pytest.raises(NotSupportedError) as exc:

        class Pair(Base, Projection):
            product_id = Identifier(identifier=True)

        test_domain.register(Pair)

    message = exc.value.args[0]["_projection"][0]
    assert "projection Pair: customer_id, product_id." in message


def test_subclass_of_abstract_base_adding_second_identifier_raises(test_domain):
    class Base(Projection, abstract=True):
        customer_id = Identifier(identifier=True)

    with pytest.raises(NotSupportedError) as exc:

        class Pair(Base, Projection):
            product_id = Identifier(identifier=True)

        test_domain.register(Pair)

    message = exc.value.args[0]["_projection"][0]
    assert "projection Pair: customer_id, product_id." in message


def test_subclass_of_abstract_base_with_two_identifiers_raises(test_domain):
    class Base(Projection, abstract=True):
        customer_id = Identifier(identifier=True)
        product_id = Identifier(identifier=True)

    with pytest.raises(NotSupportedError) as exc:

        class Pair(Base, Projection):
            quantity = Integer(default=0)

        test_domain.register(Pair)

    message = exc.value.args[0]["_projection"][0]
    assert "projection Pair: customer_id, product_id." in message


def test_subclass_of_abstract_base_with_one_identifier_registers(test_domain):
    class Base(Projection, abstract=True):
        customer_id = Identifier(identifier=True)

    class Pair(Base, Projection):
        quantity = Integer(default=0)

    test_domain.register(Pair)

    assert id_field(Pair).field_name == "customer_id"


def test_subclass_of_explicit_abstract_base_adding_second_identifier_raises(
    test_domain,
):
    class Base(Projection, abstract=True):
        customer_id = Identifier(identifier=True)

    test_domain.register(Base)

    with pytest.raises(NotSupportedError) as exc:

        class Pair(Base, Projection):
            product_id = Identifier(identifier=True)

        test_domain.register(Pair)

    message = exc.value.args[0]["_projection"][0]
    assert "projection Pair: customer_id, product_id." in message
