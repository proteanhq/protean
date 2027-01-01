import re
from pathlib import Path

import pytest

from protean import Aggregate, Domain, EventHandler
from protean.exceptions import IncorrectUsageError
from protean.server.subscription.config_resolver import ConfigResolver
from protean.server.subscription.profiles import (
    PROFILE_DEFAULTS,
    SubscriptionProfile,
)
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain

GUIDE = Path(__file__).parents[4] / "docs/guides/server/tuning-subscriptions.md"


class Report(Aggregate):
    pass


class OrderReportProjector(EventHandler, part_of=Report):
    pass


class NotificationHandler(EventHandler, part_of=Report):
    pass


@pytest.mark.parametrize(
    ("line", "handler", "base", "overrides"),
    [
        ('profile = "batch"', OrderReportProjector, SubscriptionProfile.BATCH, {}),
        (
            'profile = "fast"',
            NotificationHandler,
            SubscriptionProfile.FAST,
            {"messages_per_tick": 25},
        ),
        (
            'profile = "reporting"',
            OrderReportProjector,
            SubscriptionProfile.BATCH,
            {"messages_per_tick": 1000, "max_retries": 10},
        ),
    ],
    ids=["built_in", "one_override", "custom"],
)
def test_each_profile_block_resolves_to_its_settings(
    tmp_path, line, handler, base, overrides
):
    blocks = re.findall(
        r"^```toml\n(.*?)^```", GUIDE.read_text("utf-8"), re.MULTILINE | re.DOTALL
    )
    [block] = [block for block in blocks if line in block]
    (tmp_path / "domain.toml").write_text(block, encoding="utf-8")

    config = ConfigResolver(Domain(root_path=str(tmp_path), name="Guide")).resolve(
        handler
    )

    expected = {**PROFILE_DEFAULTS[base], **overrides}
    assert {name: getattr(config, name) for name in expected} == expected


def test_sequential_by_partitions_the_order_stream_by_order_id():
    example = load_example("guides/server/tuning-subscriptions/001/domain.py")

    assert example.OrderHandler.meta_.sequential_by == "order_id"
    assert example.domain._partition_keys == {"shop::order": "order_id"}


def test_each_event_carries_its_order_id_as_the_partition_key():
    example = load_example("guides/server/tuning-subscriptions/001/domain.py")

    with example.domain.domain_context():
        first = example.place_order(10.0)
        second = example.place_order(20.0)
        rows = example.domain._get_outbox_repo("default").query.all().items

    assert sorted(row.partition_key for row in rows) == sorted(
        [first.order_id, second.order_id]
    )


def test_a_key_the_event_does_not_carry_fails_at_init():
    example = load_example("guides/server/tuning-subscriptions/001/domain.py")
    example.OrderHandler.meta_.sequential_by = "customer_id"

    with pytest.raises(IncorrectUsageError, match="sequential_by='customer_id'"):
        example.domain.init()
