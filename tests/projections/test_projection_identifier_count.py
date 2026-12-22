"""A projection declares exactly one identifier field.

A non-abstract projection with two fields marked ``identifier=True`` raises
``NotSupportedError`` when its class is created.
"""

from uuid import UUID

import pytest

from protean import Projection
from protean.domain import Domain
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields import Identifier, Integer, String, field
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


@pytest.fixture
def uuid_domain():
    domain = Domain(name="Test")
    domain.config["identity_type"] = "uuid"
    try:
        with domain.domain_context():
            yield domain
    finally:
        domain.close()


class Tally(Projection):
    count: int = 0


class TestAddedId:
    def test_a_subclass_path_projection_gets_a_uuid_id(self, uuid_domain):
        uuid_domain.register(Tally)
        uuid_domain.init(traverse=False)

        assert id_field(Tally).field_name == "id"
        assert type(Tally().id) is UUID

    def test_a_decorator_registered_projection_gets_a_uuid_id(self, uuid_domain):
        @uuid_domain.projection
        class Score:
            points: int = 0

        uuid_domain.init(traverse=False)

        assert id_field(Score).field_name == "id"
        assert type(Score().id) is UUID

    def test_auto_add_id_field_false_raises(self, test_domain):
        with pytest.raises(ConfigurationError) as exc:

            @test_domain.projection(auto_add_id_field=False)
            class Score:
                points: int = 0

        assert "auto_add_id_field" in str(exc.value)

    def test_a_subclass_of_an_abstract_decorator_base_gets_an_id(self, uuid_domain):
        @uuid_domain.projection(abstract=True)
        class Base:
            age: int = 0

        class View(Base):
            name: str

        uuid_domain.register(View)
        uuid_domain.init(traverse=False)

        assert id_field(Base) is None
        assert id_field(View).field_name == "id"
        assert type(View(name="x").id) is UUID

    def test_a_subclass_declaring_an_identifier_under_a_base_with_the_added_id_raises(
        self,
    ):
        class Base(Projection):
            points: int = 0

        with pytest.raises(NotSupportedError) as exc:

            class Pair(Base):
                pair_id = Identifier(identifier=True)

        assert "found in projection Pair: id, pair_id." in str(exc.value)

    def test_a_decorated_subclass_declaring_an_identifier_under_a_registered_abstract_base_raises(
        self, test_domain
    ):
        class Base(Projection):
            name: str

        test_domain.register(Base, abstract=True)

        with pytest.raises(NotSupportedError) as exc:

            @test_domain.projection
            class Pair(Base):
                pair_id: str = field(identifier=True, max_length=50)

        assert "found in projection Pair: id, pair_id." in str(exc.value)


class KeyMixin:
    code: str = field(identifier=True, max_length=50)


class TestIdentifierOnAPlainBase:
    def test_a_decorated_projection_raises(self, test_domain):
        with pytest.raises(IncorrectUsageError) as exc:

            @test_domain.projection
            class Prices(KeyMixin):
                name: str

        assert str(exc.value) == (
            "Projection `Prices` inherits the identifier `code` from `KeyMixin`, "
            "which is not a projection. `Prices` does not take that identifier. "
            "Declare `code` on `Prices` or on an abstract projection base."
        )

    def test_a_subclass_path_projection_takes_a_field_call_identifier(
        self, test_domain
    ):
        class Prices(KeyMixin, Projection):
            name: str

        test_domain.register(Prices)
        test_domain.init(traverse=False)

        assert id_field(Prices).field_name == "code"
        assert set(Prices.model_fields) == {"code", "name"}

    def test_a_subclass_path_projection_raises_for_a_field_function(self):
        class KeyMixin:
            code = Identifier(identifier=True)

        with pytest.raises(IncorrectUsageError) as exc:

            class Prices(KeyMixin, Projection):
                name: str

        assert "inherits the identifier `code` from `KeyMixin`" in str(exc.value)

    def test_a_decorated_projection_that_redeclares_the_identifier_builds(
        self, test_domain
    ):
        @test_domain.projection
        class Prices(KeyMixin):
            code: str = field(identifier=True, max_length=50)
            name: str

        test_domain.init(traverse=False)

        assert id_field(Prices).field_name == "code"

    def test_a_subclass_path_projection_that_redeclares_the_identifier_builds(
        self, test_domain
    ):
        class Prices(KeyMixin, Projection):
            code: str = field(identifier=True, max_length=50)
            name: str

        test_domain.register(Prices)
        test_domain.init(traverse=False)

        assert id_field(Prices).field_name == "code"

    def test_a_plain_base_with_no_identifier_builds(self, test_domain):
        class NameMixin:
            label = "x"

        @test_domain.projection
        class Prices(NameMixin):
            name: str

        test_domain.init(traverse=False)

        assert id_field(Prices).field_name == "id"

    def test_an_id_inherited_from_a_plain_base_that_is_not_the_identifier_raises(
        self,
    ):
        class IdMixin:
            id: str = "x"

        with pytest.raises(IncorrectUsageError) as exc:

            class Prices(Projection, IdMixin):
                code: str = field(identifier=True, max_length=50)

        assert str(exc.value) == (
            "`Prices` declares a field named `id` that is not its identifier. "
            "On an aggregate, an entity or a projection, `id` is the identifier. "
            "Mark `id` with `identifier=True`, or rename the field."
        )
