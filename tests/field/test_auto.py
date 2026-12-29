import random
import re
import time
from uuid import UUID

import pytest

from protean import Aggregate, Projection
from protean.exceptions import IncorrectUsageError
from protean.fields import Auto, String, auto
from tests.shared import assert_int_is_uuid, assert_str_is_uuid


def gen_ids() -> str:
    timestamp = int(time.time() * 1000)
    return f"id-{timestamp}-{random.randint(0, 1000)}"


def gen_ids2() -> str:
    timestamp = int(time.time() * 1000)
    return f"foo-{timestamp}-{random.randint(0, 1000)}"


def gen_ids3() -> int:
    return int(time.time() * 1000)


class AutoTest(Aggregate):
    auto_field: str = auto(identifier=True)


class AutoTestWithTwoAutoFields(Aggregate):
    auto_field1: str = auto()
    auto_field2: str = auto()


class AutoTestProjection(Projection):
    auto_field1: str = auto(identifier=True)


class AutoTestProjectionWithAutoField(Projection):
    identifier: str = auto(identifier=True)
    auto_field1: str = auto()


class AutoTestWithStringIdentity(Aggregate):
    auto_field: Auto(identifier=True, identity_type="string")


class AutoTestWithIntegerIdentity(Aggregate):
    auto_field: Auto(identifier=True, identity_type="integer")


class AutoTestWithUuidIdentity(Aggregate):
    auto_field: Auto(identifier=True, identity_type="uuid")


class AutoTestWithFunctionStrategy(Aggregate):
    auto_field: Auto(identifier=True, identity_strategy="function")


class AutoTestWithIdentityFunction(Aggregate):
    auto_field: Auto(
        identifier=True,
        identity_strategy="function",
        identity_function=gen_ids2,
    )


class AutoTestWithIntegerIdentityFunction(Aggregate):
    auto_field: Auto(
        identifier=True,
        identity_strategy="function",
        identity_function=gen_ids3,
        identity_type="integer",
    )


class DefaultIdAggregate(Aggregate):
    name: str | None = None


class UuidAggregate(Aggregate):
    auto_id: Auto(identifier=True, identity_type="uuid")


class StrAggregate(Aggregate):
    auto_id: Auto(identifier=True, identity_type="string")


class CoerceAggregate(Aggregate):
    auto_id: Auto(identifier=True)


class RoundTripAggregate(Aggregate):
    name: str | None = None


class UuidRoundTrip(Aggregate):
    auto_id: Auto(identifier=True, identity_type="uuid")


class EqualityAggregate(Aggregate):
    name: str | None = None


class TestIncrementIsRemoved:
    @pytest.mark.parametrize(
        "arguments",
        [
            {"increment": True},
            {"identifier": True, "increment": True},
            {"increment": False},
            {"increment": None},
        ],
        ids=[
            "increment",
            "increment-identifier",
            "increment-false",
            "increment-none",
        ],
    )
    def test_a_field_with_increment_raises_and_names_the_replacement(self, arguments):
        with pytest.raises(IncorrectUsageError) as exc:

            class Ticket(Aggregate):
                number = Auto(**arguments)

        message = str(exc.value)
        assert "field(default_factory=..., unique=True)" in message
        assert "Leave `unique=True` out on an event-sourced aggregate" in message

    def test_a_positional_argument_raises(self):
        with pytest.raises(TypeError):
            Auto(True)


class TestValueGeneration:
    def test_automatic_uuid_generation_of_identity_field(self, test_domain):
        test_domain.register(AutoTest)

        auto = AutoTest()

        assert isinstance(auto.auto_field, str)
        assert_str_is_uuid(str(auto.auto_field))
        assert auto.to_dict() == {"_version": -1, "auto_field": str(auto.auto_field)}

    def test_automatic_uuid_generation_of_non_identifier_fields(self, test_domain):
        test_domain.register(AutoTestWithTwoAutoFields)

        auto = AutoTestWithTwoAutoFields()

        assert_str_is_uuid(str(auto.auto_field1))
        assert_str_is_uuid(str(auto.auto_field2))

        assert auto.to_dict() == {
            "_version": -1,
            "id": str(auto.id),
            "auto_field1": str(auto.auto_field1),
            "auto_field2": str(auto.auto_field2),
        }

    def test_automatic_uuid_generation_of_identifier_fields_in_projections(
        self, test_domain
    ):
        test_domain.register(AutoTestProjection)

        auto = AutoTestProjection()

        assert_str_is_uuid(str(auto.auto_field1))

        assert auto.to_dict() == {
            "auto_field1": str(auto.auto_field1),
        }

    def test_automatic_uuid_generation_of_non_identifier_fields_in_projections(
        self, test_domain
    ):
        test_domain.register(AutoTestProjectionWithAutoField)

        auto = AutoTestProjectionWithAutoField()

        assert_str_is_uuid(str(auto.auto_field1))

        assert auto.to_dict() == {
            "identifier": str(auto.identifier),
            "auto_field1": str(auto.auto_field1),
        }

    def test_specifying_explicit_values_for_auto_field(self, test_domain):
        test_domain.register(AutoTest)

        uuid1 = "123e4567-e89b-12d3-a456-426614174000"
        auto1 = AutoTest(auto_field=uuid1)
        assert auto1.auto_field == uuid1


class TestCustomIdentityType:
    def test_default_identity_type(self, test_domain):
        test_domain.register(AutoTest)
        test_domain.init(traverse=False)

        with test_domain.domain_context():
            auto = AutoTest()

            assert isinstance(auto.auto_field, str)
            assert_str_is_uuid(auto.auto_field)

    def test_str_identity_type(self, test_domain):
        test_domain.register(AutoTestWithStringIdentity)
        test_domain.init(traverse=False)

        with test_domain.domain_context():
            auto = AutoTestWithStringIdentity()

            assert isinstance(auto.auto_field, str)
            assert_str_is_uuid(auto.auto_field)

    def test_integer_identity_type(self, test_domain):
        test_domain.register(AutoTestWithIntegerIdentity)
        test_domain.init(traverse=False)

        with test_domain.domain_context():
            auto = AutoTestWithIntegerIdentity()

            # identity_type="integer" generates ``uuid4().int``. The field's
            # python_type is str, so ``validate_default`` coerces the value to a
            # string. A value loaded from the database is a string too.
            assert isinstance(auto.auto_field, str)
            assert_int_is_uuid(int(auto.auto_field))

    def test_uuid_identity_type(self, test_domain):
        test_domain.register(AutoTestWithUuidIdentity)
        test_domain.init(traverse=False)

        with test_domain.domain_context():
            auto = AutoTestWithUuidIdentity()

            # identity_type="uuid" generates a UUID. The field's python_type is
            # str, so ``validate_default`` coerces the value to a string. A value
            # loaded from the database is a string too.
            assert isinstance(auto.auto_field, str)
            assert UUID(auto.auto_field).version == 4


class TestCustomIdentityStrategy:
    @pytest.fixture(autouse=True)
    def customized_domain(self, test_domain):
        test_domain.config["identity_strategy"] = "function"
        test_domain._identity_function = gen_ids
        return test_domain

    def test_function_identity_strategy_with_default_domain_identity_function(
        self, customized_domain
    ):
        customized_domain.register(AutoTestWithFunctionStrategy)
        customized_domain.init(traverse=False)

        with customized_domain.domain_context():
            auto = AutoTestWithFunctionStrategy()

            assert isinstance(auto.auto_field, str)
            assert bool(re.match(r"^id-\d{13}-\d+$", auto.auto_field)) is True

    def test_custom_identity_strategy_with_lambda(self, customized_domain):
        customized_domain.register(AutoTestWithIdentityFunction)
        customized_domain.init(traverse=False)

        with customized_domain.domain_context():
            auto = AutoTestWithIdentityFunction()

            assert isinstance(auto.auto_field, str)
            assert bool(re.match(r"^foo-\d{13}-\d+$", auto.auto_field)) is True

    def test_function_identity_strategy_with_custom_identity_type_and_custom_function(
        self, customized_domain
    ):
        customized_domain.register(AutoTestWithIntegerIdentityFunction)
        customized_domain.init(traverse=False)

        with customized_domain.domain_context():
            auto = AutoTestWithIntegerIdentityFunction()

            # The custom function returns int. The field's python_type is str,
            # so ``validate_default`` coerces the value to str.
            assert isinstance(auto.auto_field, str)
            assert int(auto.auto_field) > 0


class TestIdentityCoercionConsistency:
    """``FieldSpec`` sets ``validate_default=True``, so an identity is a str in memory and after a database load."""

    def test_default_identity_type_is_str(self, test_domain):
        test_domain.register(DefaultIdAggregate)
        test_domain.init(traverse=False)

        with test_domain.domain_context():
            agg = DefaultIdAggregate(name="test")
            assert isinstance(agg.id, str)

    def test_uuid_identity_type_coerced_to_str(self, test_domain):
        test_domain.register(UuidAggregate)
        test_domain.init(traverse=False)

        with test_domain.domain_context():
            agg = UuidAggregate()
            assert isinstance(agg.auto_id, str)
            parsed = UUID(agg.auto_id)
            assert parsed.version == 4

    def test_string_identity_type_is_str(self, test_domain):
        test_domain.register(StrAggregate)
        test_domain.init(traverse=False)

        with test_domain.domain_context():
            agg = StrAggregate()
            assert isinstance(agg.auto_id, str)

    def test_explicit_uuid_value_coerced_to_str(self, test_domain):
        from uuid import uuid4

        test_domain.register(CoerceAggregate)
        test_domain.init(traverse=False)

        with test_domain.domain_context():
            uuid_val = uuid4()
            agg = CoerceAggregate(auto_id=uuid_val)
            assert isinstance(agg.auto_id, str)
            assert agg.auto_id == str(uuid_val)

    def test_upper_case_uuid_text_is_kept_as_given(self, test_domain):
        from uuid import uuid4

        test_domain.register(UuidAggregate)
        test_domain.init(traverse=False)

        with test_domain.domain_context():
            text = str(uuid4()).upper()
            agg = UuidAggregate(auto_id=text)
            assert agg.auto_id == text


class TestIdentityConsistencyAcrossPersistence:
    """These tests use the default memory provider and need no external database."""

    def test_identity_type_consistent_after_round_trip(self, test_domain):
        test_domain.register(RoundTripAggregate)
        test_domain.init(traverse=False)

        with test_domain.domain_context():
            agg = RoundTripAggregate(name="test")
            original_id = agg.id
            assert isinstance(original_id, str)

            test_domain.repository_for(RoundTripAggregate).add(agg)

            loaded = test_domain.repository_for(RoundTripAggregate).get(original_id)
            assert loaded.id == original_id
            assert type(loaded.id) is type(original_id)

    def test_uuid_identity_consistent_after_round_trip(self, test_domain):
        test_domain.register(UuidRoundTrip)
        test_domain.init(traverse=False)

        with test_domain.domain_context():
            agg = UuidRoundTrip()
            original_id = agg.auto_id
            assert isinstance(original_id, str)

            test_domain.repository_for(UuidRoundTrip).add(agg)

            loaded = test_domain.repository_for(UuidRoundTrip).get(original_id)
            assert loaded.auto_id == original_id
            assert isinstance(loaded.auto_id, str)

    def test_identity_equality_after_round_trip(self, test_domain):
        """A UUID in memory and a str loaded from the database would compare unequal."""
        test_domain.register(EqualityAggregate)
        test_domain.init(traverse=False)

        with test_domain.domain_context():
            agg = EqualityAggregate(name="test")
            in_memory_id = agg.id

            test_domain.repository_for(EqualityAggregate).add(agg)
            loaded = test_domain.repository_for(EqualityAggregate).get(in_memory_id)

            assert loaded.id == in_memory_id
            assert type(loaded.id) is type(in_memory_id) is str


def test_legacy_auto_surrogate_keys_use_identity_settings(test_domain):
    """Surrogate ``Auto`` fields use domain or field identity settings.

    #2352
    """

    class Account(Aggregate):
        email = String(identifier=True)
        account_key = Auto()
        invoice_key = Auto(
            identity_strategy="function", identity_function=lambda: "INV-1"
        )

    test_domain.config["identity_strategy"] = "function"
    test_domain._identity_function = lambda: "DOMAIN-1"
    test_domain.register(Account)
    test_domain.init(traverse=False)

    account = Account(email="account@example.com")

    assert account.account_key == "DOMAIN-1"
    assert account.invoice_key == "INV-1"
