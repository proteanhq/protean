"""A projection refuses an assignment to a frozen field after construction."""

from enum import Enum

import pytest

from protean import Projection
from protean.exceptions import InvalidOperationError, ValidationError
from protean.fields import field

FROZEN = ["is frozen and cannot be changed"]


class Tier(Enum):
    BASIC = "BASIC"
    GOLD = "GOLD"
    CLOSED = "CLOSED"


class CustomerSummary(Projection):
    customer_id: str = field(identifier=True, frozen=True, max_length=50)
    channel: str = field(frozen=True)
    region: str | None = field(max_length=10, frozen=True, default=None)
    name: str | None = field(default=None)
    tier: Tier = field(
        default=Tier.BASIC, transitions={Tier.BASIC: [Tier.GOLD]}, frozen=True
    )


class OrderSummary(Projection):
    order_id: str = field(identifier=True, max_length=50)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(CustomerSummary)
    test_domain.register(OrderSummary)
    test_domain.init(traverse=False)


@pytest.fixture
def summary() -> CustomerSummary:
    return CustomerSummary(customer_id="1", channel="web", region="eu")


def test_construction_sets_the_field(summary):
    assert summary.channel == "web"
    assert summary.region == "eu"


@pytest.mark.parametrize("name", ["channel", "region"])
def test_assignment_raises_and_keeps_the_value(summary, name):
    before = getattr(summary, name)

    with pytest.raises(ValidationError) as exc:
        setattr(summary, name, "other")

    assert exc.value.messages == {name: FROZEN}
    assert getattr(summary, name) == before


def test_frozen_runs_before_the_identifier_check(summary):
    with pytest.raises(ValidationError) as exc:
        summary.customer_id = "2"

    assert exc.value.messages == {"customer_id": FROZEN}


def test_frozen_runs_before_the_transition_check(summary):
    with pytest.raises(ValidationError) as exc:
        summary.tier = Tier.CLOSED

    assert exc.value.messages == {"tier": FROZEN}
    assert summary.tier == Tier.BASIC


def test_delete_raises_and_keeps_the_value(summary):
    with pytest.raises(ValidationError) as exc:
        del summary.channel

    assert exc.value.messages == {"channel": FROZEN}
    assert summary.channel == "web"


def test_identifier_without_frozen_keeps_its_own_refusal():
    order = OrderSummary(order_id="1")

    with pytest.raises(InvalidOperationError):
        order.order_id = "2"


def test_a_field_that_is_not_frozen_still_assigns(summary):
    summary.name = "Al"
    assert summary.name == "Al"
