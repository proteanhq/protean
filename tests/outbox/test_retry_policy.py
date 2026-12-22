"""The outbox retry schedule built from ``[outbox.retry]``."""

import math
import random
from datetime import UTC, datetime, timedelta

import pytest

from protean.domain.config import _default_config
from protean.exceptions import ConfigurationError
from protean.utils.eventing import DomainMeta, MessageHeaders, Metadata
from protean.utils.outbox import Outbox, RetryPolicy
from tests.shared import FrozenClock


class FixedUniform(random.Random):
    """Returns one end of the jitter range so the schedule is exact."""

    def __init__(self, upper: bool) -> None:
        super().__init__()
        self.upper = upper

    def uniform(self, a: float, b: float) -> float:
        return b if self.upper else a


def no_jitter(**kwargs) -> RetryPolicy:
    return RetryPolicy(jitter=False, **kwargs)


def jittered(upper: bool, **kwargs) -> RetryPolicy:
    return RetryPolicy(jitter=True, rng=FixedUniform(upper), **kwargs)


def new_message(max_retries: int = 3) -> Outbox:
    """Build an unsaved outbox row. Needs an active domain that registers ``Outbox``."""
    return Outbox.create_message(
        message_id="message-1",
        stream_name="test-stream",
        message_type="TestEvent",
        data={},
        metadata=Metadata(
            headers=MessageHeaders(id="message-1", type="TestEvent"),
            domain=DomainMeta(kind="event"),
        ),
        max_retries=max_retries,
    )


class TestBackoffSchedule:
    def test_first_failure_waits_the_base_delay(self):
        assert no_jitter(base_delay_seconds=5).delay_seconds(1) == 5

    def test_each_failure_multiplies_the_wait(self):
        policy = no_jitter(
            base_delay_seconds=60, backoff_multiplier=2, max_backoff_seconds=3600
        )

        delays = [policy.delay_seconds(n) for n in (1, 2, 3, 4)]

        assert delays == [60, 120, 240, 480]

    def test_backoff_multiplier_sets_the_growth(self):
        policy = no_jitter(
            base_delay_seconds=1, backoff_multiplier=10, max_backoff_seconds=3600
        )

        delays = [policy.delay_seconds(n) for n in (1, 2, 3)]

        assert delays == [1, 10, 100]

    def test_max_backoff_caps_the_wait(self):
        policy = no_jitter(
            base_delay_seconds=1, backoff_multiplier=10, max_backoff_seconds=5
        )

        delays = [policy.delay_seconds(n) for n in (1, 2, 3)]

        assert delays == [1, 5, 5]

    def test_base_delay_above_the_cap_waits_the_cap(self):
        policy = no_jitter(base_delay_seconds=120, max_backoff_seconds=60)

        assert policy.delay_seconds(1) == 60

    def test_failure_count_below_one_waits_the_base_delay(self):
        assert no_jitter(base_delay_seconds=7).delay_seconds(0) == 7

    @pytest.mark.parametrize(
        "base, multiplier", [(1.0, 2.0), (1, 2.0)], ids=["float-base", "int-base"]
    )
    def test_large_failure_count_caps_without_overflow(self, base, multiplier):
        policy = no_jitter(
            base_delay_seconds=base,
            backoff_multiplier=multiplier,
            max_backoff_seconds=300,
        )

        assert policy.delay_seconds(5000) == 300

    def test_overflowed_power_with_a_tiny_base_stays_under_the_cap(self):
        policy = no_jitter(
            base_delay_seconds=1e-308,
            backoff_multiplier=1e155,
            max_backoff_seconds=3600,
        )

        assert policy.delay_seconds(3) == pytest.approx(100)

    def test_overflowed_power_with_a_zero_base_waits_zero(self):
        policy = no_jitter(
            base_delay_seconds=0,
            backoff_multiplier=1e155,
            max_backoff_seconds=3600,
        )

        assert policy.delay_seconds(4) == 0


class TestJitter:
    def test_jitter_off_gives_the_exact_wait(self):
        policy = RetryPolicy(
            base_delay_seconds=40, jitter=False, rng=FixedUniform(upper=True)
        )

        assert policy.delay_seconds(1) == 40

    def test_jitter_on_scales_the_wait_up_to_the_factor(self):
        policy = jittered(True, base_delay_seconds=40, jitter_factor=0.25)

        assert policy.delay_seconds(1) == pytest.approx(50)

    def test_jitter_on_scales_the_wait_down_to_the_factor(self):
        policy = jittered(False, base_delay_seconds=40, jitter_factor=0.25)

        assert policy.delay_seconds(1) == pytest.approx(30)

    def test_jitter_factor_sets_the_spread(self):
        policy = jittered(True, base_delay_seconds=40, jitter_factor=0.5)

        assert policy.delay_seconds(1) == pytest.approx(60)

    def test_upward_jitter_at_the_cap_lands_below_the_cap(self):
        policy = jittered(
            True,
            base_delay_seconds=100,
            max_backoff_seconds=100,
            jitter_factor=0.25,
        )

        assert policy.delay_seconds(3) == pytest.approx(75)

    def test_jitter_at_the_cap_spreads_the_waits(self):
        policy = RetryPolicy(
            base_delay_seconds=100,
            max_backoff_seconds=100,
            jitter_factor=0.25,
            rng=random.Random(3),
        )

        delays = [policy.delay_seconds(5) for _ in range(200)]

        assert all(75 <= delay <= 100 for delay in delays)
        assert sum(delay == 100 for delay in delays) <= 1

    def test_seeded_rng_repeats_the_schedule(self):
        def schedule(seed: int) -> list[float]:
            policy = RetryPolicy(
                base_delay_seconds=60, max_backoff_seconds=3600, rng=random.Random(seed)
            )
            return [policy.delay_seconds(n) for n in (1, 2, 3)]

        first = schedule(7)

        assert first == schedule(7)
        for delay, base in zip(first, (60, 120, 240), strict=True):
            assert base * 0.75 <= delay <= base * 1.25
        assert first != [60, 120, 240]


class TestFromConfig:
    def test_missing_keys_take_the_defaults(self):
        assert RetryPolicy.from_config({}) == RetryPolicy()

    def test_class_defaults_match_the_domain_config_defaults(self):
        retry = _default_config()["outbox"]["retry"]

        assert RetryPolicy.from_config(retry) == RetryPolicy()

    def test_rejects_an_unknown_key(self):
        with pytest.raises(ConfigurationError, match=r"unknown keys \['base_delay'\]"):
            RetryPolicy.from_config({"base_delay": 5})

    def test_reads_every_key(self):
        policy = RetryPolicy.from_config(
            {
                "max_attempts": 5,
                "base_delay_seconds": 30,
                "max_backoff_seconds": 1800,
                "backoff_multiplier": 3,
                "jitter": False,
                "jitter_factor": 0.1,
            }
        )

        assert policy == RetryPolicy(
            max_attempts=5,
            base_delay_seconds=30,
            max_backoff_seconds=1800,
            backoff_multiplier=3,
            jitter=False,
            jitter_factor=0.1,
        )

    @pytest.mark.parametrize(
        "key",
        [
            "base_delay_seconds",
            "max_backoff_seconds",
            "backoff_multiplier",
            "jitter_factor",
        ],
    )
    @pytest.mark.parametrize(
        "value", ["60", -1, True, None, math.nan, math.inf, 10**1000]
    )
    def test_rejects_a_number_key_with_a_bad_value(self, key, value):
        with pytest.raises(ConfigurationError, match=f"outbox.retry.{key} must"):
            RetryPolicy.from_config({key: value})

    @pytest.mark.parametrize(
        "key, value, limits",
        [
            ("jitter_factor", 1.5, "from 0 to 1"),
            ("backoff_multiplier", 0.5, "of at least 1"),
        ],
    )
    def test_rejects_a_number_out_of_range(self, key, value, limits):
        with pytest.raises(ConfigurationError, match=limits):
            RetryPolicy.from_config({key: value})

    @pytest.mark.parametrize("value", [0, -1, 2.5, "3", True, None])
    def test_rejects_a_max_attempts_that_is_not_a_whole_number_of_one_or_more(
        self, value
    ):
        with pytest.raises(ConfigurationError, match="outbox.retry.max_attempts"):
            RetryPolicy.from_config({"max_attempts": value})

    @pytest.mark.parametrize("value", ["false", 0, 1, None])
    def test_rejects_a_jitter_flag_that_is_not_a_boolean(self, value):
        with pytest.raises(ConfigurationError, match="outbox.retry.jitter must"):
            RetryPolicy.from_config({"jitter": value})


class TestMarkFailedSchedulesFromThePolicy:
    INSTANT = datetime(2030, 1, 1, 12, 0, 0, tzinfo=UTC)

    @pytest.fixture
    def message(self, test_domain):
        test_domain.register(Outbox)
        test_domain.init(traverse=False)
        test_domain.clock = FrozenClock(self.INSTANT)
        return new_message(max_retries=10)

    def test_successive_failures_follow_the_schedule(self, message):
        policy = no_jitter(
            base_delay_seconds=1, backoff_multiplier=10, max_backoff_seconds=5
        )

        waits = []
        for _ in range(3):
            message.mark_failed(RuntimeError("broker down"), retry_policy=policy)
            waits.append(message.next_retry_at - self.INSTANT)

        assert waits == [
            timedelta(seconds=1),
            timedelta(seconds=5),
            timedelta(seconds=5),
        ]

    def test_no_policy_uses_the_default_schedule(self, message):
        message.mark_failed(RuntimeError("broker down"))

        wait = (message.next_retry_at - self.INSTANT).total_seconds()
        assert 0.75 <= wait <= 1.25
