import pytest

from protean.adapters.broker.redis import RedisBroker


@pytest.fixture
def redis_broker(test_domain):
    return test_domain.brokers["default"]


@pytest.mark.redis
def test_reinit_keeps_redis_connection_alive(redis_broker, test_domain):
    """Re-running ``domain.init()`` keeps the live Redis connection open.

    The Engine's subscription holds the ``RedisBroker`` instance. ``init()``
    closed that instance and set ``redis_instance`` to ``None``. Every later
    blocking read then raised ``AttributeError`` until the process restarted (#1213).
    """
    assert isinstance(redis_broker._adapter, RedisBroker)
    assert redis_broker._adapter.redis_instance is not None

    # A scheduler cron tick re-initializes the domain the same way.
    test_domain.init(traverse=False)

    assert test_domain.brokers["default"] is redis_broker
    assert redis_broker._adapter.redis_instance is not None


@pytest.mark.redis
def test_redis_broker_still_reads_after_reinit(redis_broker, test_domain):
    stream = "reinit_stream"
    consumer_group = "reinit_group"

    redis_broker.publish(stream, {"data": "before-reinit"})

    test_domain.init(traverse=False)

    # The Engine reads through a reference it captured before ``init()``, like
    # this one.
    result = redis_broker.get_next(stream, consumer_group)
    assert result is not None
    assert result[1] == {"data": "before-reinit"}
