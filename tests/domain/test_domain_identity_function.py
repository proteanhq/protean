import random
import re
import time

import pytest

from protean import Aggregate
from protean.domain import Domain
from protean.exceptions import ConfigurationError
from protean.fields import auto


class SampleAggregate(Aggregate):
    id: str = auto(identifier=True, max_length=40)


class SampleAggregateWithAutoField(Aggregate):
    aggregate_id: str = auto(identifier=True, max_length=255)


def gen_ids(prefix="id"):
    timestamp = int(time.time() * 1000)
    return f"{prefix}-{timestamp}-{random.randint(0, 1000)}"


def test_domain_accepts_custom_identity_function():
    domain = Domain(identity_function=gen_ids)

    assert domain._identity_function == gen_ids

    pattern = r"^id-\d{13}-\d+$"
    id_value = domain._identity_function()
    assert bool(re.match(pattern, id_value)) is True


def test_domain_identity_function_can_be_specified_with_lambda():
    domain = Domain(identity_function=lambda: gen_ids("foo"))

    pattern = r"^foo-\d{13}-\d+$"
    id_value = domain._identity_function()
    assert bool(re.match(pattern, id_value)) is True


def test_domain_identity_function_is_used_to_generate_identity():
    domain = Domain(identity_function=gen_ids)
    try:
        domain.config["identity_strategy"] = "function"

        domain.register(SampleAggregate)
        domain.init(traverse=False)

        with domain.domain_context():
            aggregate = SampleAggregate()
            assert aggregate.id is not None
            assert bool(re.match(r"^id-\d{13}-\d+$", aggregate.id)) is True
    finally:
        domain.close()


def test_domain_identity_function_with_params_is_used_to_generate_identity():
    domain = Domain(identity_function=lambda: gen_ids("foo"))
    try:
        domain.config["identity_strategy"] = "function"

        domain.register(SampleAggregate)
        domain.init(traverse=False)

        with domain.domain_context():
            aggregate = SampleAggregate()
            assert aggregate.id is not None
            assert bool(re.match(r"^foo-\d{13}-\d+$", aggregate.id)) is True
    finally:
        domain.close()


def test_domain_identity_function_is_used_with_explicit_auto_field():
    domain = Domain(identity_function=gen_ids)
    try:
        domain.config["identity_strategy"] = "function"

        domain.register(SampleAggregateWithAutoField)
        domain.init(traverse=False)

        with domain.domain_context():
            aggregate = SampleAggregateWithAutoField()
            assert aggregate.aggregate_id is not None
            assert bool(re.match(r"^id-\d{13}-\d+$", aggregate.aggregate_id)) is True

            aggregate2 = SampleAggregateWithAutoField(aggregate_id="foo")
            assert aggregate2.aggregate_id is not None
            assert aggregate2.aggregate_id == "foo"
    finally:
        domain.close()


def test_invalid_identity_function_raises_exception():
    domain = Domain(identity_function="foo")
    try:
        domain.config["identity_strategy"] = "function"

        domain.register(SampleAggregateWithAutoField)
        domain.init(traverse=False)

        with domain.domain_context(), pytest.raises(ConfigurationError) as exc:
            SampleAggregateWithAutoField()

        assert str(exc.value) == "Identity function is invalid"
    finally:
        domain.close()


def test_identity_function_returns_no_value():
    def return_no_value():
        return None

    domain = Domain(identity_function=return_no_value)
    try:
        domain.config["identity_strategy"] = "function"

        domain.register(SampleAggregateWithAutoField)
        domain.init(traverse=False)

        with domain.domain_context(), pytest.raises(ConfigurationError) as exc:
            SampleAggregateWithAutoField()

        assert str(exc.value) == "Failed to generate identity value"
    finally:
        domain.close()
