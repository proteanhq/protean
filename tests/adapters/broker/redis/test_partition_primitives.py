"""The partition design decision (ADR-0028) defines these Redis partition-per-key primitives."""

from uuid import uuid4

import pytest
import redis

from protean.adapters.broker.redis import RedisBroker
from protean.port.broker import BrokerCapabilities, LeaseLostError

pytestmark = pytest.mark.redis


@pytest.fixture
def broker(test_domain) -> RedisBroker:
    b = test_domain.brokers["default"]._adapter
    assert isinstance(b, RedisBroker)
    return b


def _payload(seq: int) -> dict:
    return {"data": {"seq": seq}, "metadata": {"headers": {"type": f"e{seq}"}}}


def _cat() -> str:
    return f"cat-{uuid4().hex[:8]}"


def test_advertises_stream_partitioning(broker: RedisBroker) -> None:
    assert BrokerCapabilities.STREAM_PARTITIONING in broker.capabilities


def test_partition_index_record_and_read(broker: RedisBroker) -> None:
    cat = _cat()
    broker.record_partition(cat, "a")
    broker.record_partition(cat, "b")
    broker.record_partition(cat, "a")
    assert broker.partition_keys(cat) == {"a", "b"}


def test_partition_keys_empty_for_unknown_category(broker: RedisBroker) -> None:
    assert broker.partition_keys(_cat()) == set()


def test_lease_acquire_generation_and_renew(broker: RedisBroker) -> None:
    lease = f"lease-{uuid4().hex[:8]}"
    gen_key = f"{lease}:gen"
    g1 = broker.acquire_partition_lease(lease, gen_key, "owner-1", 5000)
    assert g1 == 1
    assert broker.acquire_partition_lease(lease, gen_key, "owner-2", 5000) is None
    assert broker.renew_partition_lease(lease, "owner-1:1", 5000) is True
    assert broker.renew_partition_lease(lease, "owner-2:1", 5000) is False
    assert broker.release_partition_lease(lease, "owner-1:1") is True
    assert broker.acquire_partition_lease(lease, gen_key, "owner-2", 5000) == 2


def test_release_lease_fails_when_not_held(broker: RedisBroker) -> None:
    lease = f"lease-{uuid4().hex[:8]}"
    assert broker.release_partition_lease(lease, "owner-x:1") is False


def test_fenced_read_and_stale_owner_rejected(broker: RedisBroker) -> None:
    cat = _cat()
    stream = f"{cat}:a"
    group = "grp.Handler"
    lease = f"{group}:a:__lease__"
    gen_key = f"{group}:a:__generation__"
    for i in range(2):
        broker.publish(stream, _payload(i))
    gen = broker.acquire_partition_lease(lease, gen_key, "owner-1", 5000)
    fence = f"owner-1:{gen}"

    msgs = broker.read_partition_fenced(
        stream, group, fence, lease, fence, limit=10, new_messages=True
    )
    assert [m[1]["data"]["seq"] for m in msgs] == [0, 1]

    with pytest.raises(LeaseLostError):
        broker.read_partition_fenced(
            stream, group, "owner-0:0", lease, "owner-0:0", limit=1, new_messages=True
        )


def test_fenced_read_returns_at_most_limit_messages(broker: RedisBroker) -> None:
    cat = _cat()
    stream = f"{cat}:a"
    group = "grp.Handler"
    lease = f"{group}:a:__lease__"
    gen_key = f"{group}:a:__generation__"
    for i in range(3):
        broker.publish(stream, _payload(i))
    gen = broker.acquire_partition_lease(lease, gen_key, "owner-1", 5000)
    fence = f"owner-1:{gen}"

    first = broker.read_partition_fenced(
        stream, group, fence, lease, fence, limit=1, new_messages=True
    )
    second = broker.read_partition_fenced(
        stream, group, fence, lease, fence, limit=2, new_messages=True
    )

    assert [m[1]["data"]["seq"] for m in first] == [0]
    assert [m[1]["data"]["seq"] for m in second] == [1, 2]


def test_fenced_ack_and_stale_owner_rejected(broker: RedisBroker) -> None:
    cat = _cat()
    stream = f"{cat}:a"
    group = "grp.Handler"
    lease = f"{group}:a:__lease__"
    gen_key = f"{group}:a:__generation__"
    broker.publish(stream, _payload(0))
    gen = broker.acquire_partition_lease(lease, gen_key, "owner-1", 5000)
    fence = f"owner-1:{gen}"
    ((identifier, _),) = broker.read_partition_fenced(
        stream, group, fence, lease, fence, limit=1, new_messages=True
    )

    with pytest.raises(LeaseLostError):
        broker.ack_partition_fenced(stream, identifier, group, lease, "owner-0:0")
    assert broker.ack_partition_fenced(stream, identifier, group, lease, fence) is True


def test_reclaim_pending_via_xautoclaim(broker: RedisBroker) -> None:
    cat = _cat()
    stream = f"{cat}:a"
    group = "grp.Handler"
    lease = f"{group}:a:__lease__"
    gen_key = f"{group}:a:__generation__"
    for i in range(3):
        broker.publish(stream, _payload(i))
    gen = broker.acquire_partition_lease(lease, gen_key, "owner-1", 5000)
    fence = f"owner-1:{gen}"
    broker.read_partition_fenced(
        stream, group, fence, lease, fence, limit=3, new_messages=True
    )

    reclaimed = broker.reclaim_partition_pending(
        stream, group, "owner-2:2", min_idle_ms=0, limit=100
    )
    assert sorted(m[1]["data"]["seq"] for m in reclaimed) == [0, 1, 2]


def test_reclaim_pages_through_more_pending_than_limit(broker: RedisBroker) -> None:
    cat = _cat()
    stream = f"{cat}:a"
    group = "grp.Handler"
    lease = f"{group}:a:__lease__"
    gen_key = f"{group}:a:__generation__"
    for i in range(3):
        broker.publish(stream, _payload(i))
    gen = broker.acquire_partition_lease(lease, gen_key, "owner-1", 5000)
    fence = f"owner-1:{gen}"
    broker.read_partition_fenced(
        stream, group, fence, lease, fence, limit=3, new_messages=True
    )

    reclaimed = broker.reclaim_partition_pending(
        stream, group, "owner-2:2", min_idle_ms=0, limit=1
    )

    assert [m[1]["data"]["seq"] for m in reclaimed] == [0, 1, 2]


def test_reap_only_when_idle_and_drained(broker: RedisBroker) -> None:
    cat = _cat()
    stream = f"{cat}:a"
    group = "grp.Handler"
    broker.record_partition(cat, "a")
    broker.create_group(stream, group)
    identifier = broker.publish(stream, _payload(0))

    broker._client.xreadgroup(group, "c1", {stream: ">"}, count=1)
    assert broker.reap_partition(cat, "a", min_idle_ms=0, backfill_suffix=None) is False

    broker._client.xack(stream, group, identifier)
    assert (
        broker.reap_partition(cat, "a", min_idle_ms=10_000_000, backfill_suffix=None)
        is False
    )
    assert broker.reap_partition(cat, "a", min_idle_ms=0, backfill_suffix=None) is True
    assert "a" not in broker.partition_keys(cat)


def test_reap_is_lane_aware(broker: RedisBroker) -> None:
    # The reap deletes both lanes together, so the broker never loses a backfill
    # message.
    cat = _cat()
    main = f"{cat}:a"
    backfill = f"{cat}:a:backfill"
    group = "grp.Handler"
    broker.record_partition(cat, "a")
    broker.create_group(backfill, group)
    broker.publish(backfill, _payload(0))
    resp = broker._client.xreadgroup(group, "c1", {backfill: ">"}, count=1)
    bid = broker._decode_if_bytes(resp[0][1][0][0])

    assert (
        broker.reap_partition(cat, "a", min_idle_ms=0, backfill_suffix="backfill")
        is False
    )
    assert "a" in broker.partition_keys(cat)

    broker._client.xack(backfill, group, bid)
    assert (
        broker.reap_partition(cat, "a", min_idle_ms=0, backfill_suffix="backfill")
        is True
    )
    assert "a" not in broker.partition_keys(cat)
    assert broker._client.exists(main) == 0
    assert broker._client.exists(backfill) == 0


def test_reap_leaves_generation_counter(broker: RedisBroker) -> None:
    cat = _cat()
    stream = f"{cat}:a"
    group = "grp.Handler"
    gen_key = f"{cat}:a:__generation__"
    lease = f"{cat}:a:__lease__"
    broker.record_partition(cat, "a")
    broker.create_group(stream, group)
    ident = broker.publish(stream, _payload(0))
    broker._client.xreadgroup(group, "c1", {stream: ">"}, count=1)
    broker._client.xack(stream, group, ident)
    broker.acquire_partition_lease(lease, gen_key, "o1", 100)
    broker.release_partition_lease(lease, "o1:1")
    broker.acquire_partition_lease(lease, gen_key, "o2", 100)
    broker.release_partition_lease(lease, "o2:2")

    assert broker.reap_partition(cat, "a", min_idle_ms=0, backfill_suffix=None) is True
    # The generation is the fence token, so a re-created partition never resets it.
    assert broker.acquire_partition_lease(lease, gen_key, "o3", 100) == 3


def test_reap_blocked_by_group_behind_with_zero_pending(broker: RedisBroker) -> None:
    # Every handler on the category reads the partition stream with its own group.
    # A group with no pending entries can still have unread messages. The reap
    # waits until every group has read the whole stream.
    cat = _cat()
    stream = f"{cat}:a"
    g1 = "grp.H1"
    g2 = "grp.H2"
    broker.record_partition(cat, "a")
    broker.create_group(stream, g1)
    broker.create_group(stream, g2)
    ident = broker.publish(stream, _payload(0))

    broker._client.xreadgroup(g1, "c1", {stream: ">"}, count=1)
    broker._client.xack(stream, g1, ident)
    assert broker.reap_partition(cat, "a", min_idle_ms=0, backfill_suffix=None) is False
    assert "a" in broker.partition_keys(cat)

    broker._client.xreadgroup(g2, "c2", {stream: ">"}, count=1)
    broker._client.xack(stream, g2, ident)
    assert broker.reap_partition(cat, "a", min_idle_ms=0, backfill_suffix=None) is True
    assert "a" not in broker.partition_keys(cat)


def test_colon_bearing_partition_stream_group_roundtrips(broker: RedisBroker) -> None:
    # A partition stream name holds colons, so the group cache splits the group
    # key at its last colon.
    stream = f"dom::order:{uuid4().hex[:6]}"
    group = "tests.module.OrderHandler"
    broker.create_group(stream, group)
    broker.publish(stream, _payload(0))
    assert stream in broker._get_streams_to_check()
    assert group in broker._calculate_consumer_groups_info()["names"]


def test_parse_fenced_read_handles_empty_and_missing_fields(
    broker: RedisBroker,
) -> None:
    # An entry has no fields when another consumer claimed or deleted it.
    assert broker._parse_fenced_read(None) == []
    assert broker._parse_fenced_read([[b"s", []]]) == []
    assert broker._parse_fenced_read([[b"s", [[b"1-0", []]]]]) == []


def test_fenced_read_reraises_non_fence_response_error(
    broker: RedisBroker, monkeypatch
) -> None:
    # The broker raises a lost lease only for the FENCED reply. It lets any other
    # ResponseError reach the caller.
    def _boom(*args, **kwargs):
        raise redis.ResponseError("WRONGTYPE something else")

    monkeypatch.setattr(broker, "_lua_read_fenced", _boom)
    with pytest.raises(redis.ResponseError):
        broker.read_partition_fenced(
            "s", "g", "c", "lease", "owner:1", limit=1, new_messages=True
        )


def test_fenced_read_recovers_from_missing_group(broker: RedisBroker) -> None:
    # Another process can reap the stream and re-create it. The reap deletes the
    # stream's groups, and the group cache still lists them.
    cat = _cat()
    stream = f"{cat}:a"
    group = "grp.Handler"
    lease = f"{group}:a:__lease__"
    gen_key = f"{group}:a:__generation__"
    broker.publish(stream, _payload(0))
    gen = broker.acquire_partition_lease(lease, gen_key, "o", 5000)
    fence = f"o:{gen}"
    # Caches the group.
    broker.read_partition_fenced(
        stream, group, fence, lease, fence, limit=1, new_messages=True
    )

    broker._client.delete(stream)
    broker.publish(stream, _payload(1))

    msgs = broker.read_partition_fenced(
        stream, group, fence, lease, fence, limit=1, new_messages=True
    )
    assert [m[1]["data"]["seq"] for m in msgs] == [1]


def test_reclaim_recovers_from_missing_group(broker: RedisBroker) -> None:
    cat = _cat()
    stream = f"{cat}:a"
    group = "grp.Handler"
    broker.create_group(stream, group)  # caches group
    broker._client.delete(stream)
    assert (
        broker.reclaim_partition_pending(stream, group, "c:1", min_idle_ms=0, limit=100)
        == []
    )


def test_reclaim_propagates_broker_error(broker: RedisBroker, monkeypatch) -> None:
    # The new owner reclaims pending messages before it reads new ones. When the
    # reclaim raises, the consumer sees the error and gives up the partition. It
    # never reads new messages ahead of the pending ones.
    stream = f"{_cat()}:a"
    broker.create_group(stream, "grp.Handler")

    def _boom(*args, **kwargs):
        raise redis.ResponseError("boom")

    monkeypatch.setattr(broker.redis_instance, "xautoclaim", _boom)
    with pytest.raises(redis.ResponseError):
        broker.reclaim_partition_pending(
            stream, "grp.Handler", "c:1", min_idle_ms=0, limit=100
        )
