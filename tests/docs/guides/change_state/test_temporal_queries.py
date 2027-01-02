"""The page's example writes an event-sourced ``Order``, ``order-123``.

The first event places it, the events before ``cutoff`` add one item each, and
the events after ``cutoff`` add two items each. The page's last example adds
one more item inside a unit of work and saves it when the unit of work
commits.
"""

from datetime import timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import IncorrectUsageError, ObjectNotFoundError
from tests.docs.support import DOCS_SRC, load_example

pytestmark = pytest.mark.no_test_domain

STREAM = "shop::order-order-123"


@pytest.fixture
def example():
    module = load_example("guides/change-state/temporal-queries/001/domain.py")
    yield module
    module.domain.event_store._adapter.clear()


@pytest.fixture
def write_times(example):
    """Return the write time of each stored event, in version order.

    These are the timestamps ``as_of`` compares against.
    """
    rows = example.domain.event_store._adapter.get_stream_messages(STREAM)
    assert [row["position"] for row in rows] == list(range(8))
    return [row["time"] for row in rows]


@pytest.fixture
def repo(example):
    with example.domain.domain_context():
        yield example.domain.repository_for(example.Order)


def test_page_examples_load_the_documented_states(example):
    assert example.order_v5._version == 5
    assert example.order_v5.item_count == 7  # 1 + 1 + 1 + 2 + 2
    assert example.order_v5._is_temporal is True
    assert example.order_then._version == 3
    assert example.order_then.item_count == 3
    assert example.historical._version == 0
    assert example.historical.item_count == 0
    assert example.current.item_count == 10  # the pencil, saved on commit


def test_at_version_returns_the_state_after_that_event(repo):
    order = repo.get("order-123", at_version=5)

    assert order._version == 5
    assert order.item_count == 7
    assert order._is_temporal is True


def test_at_version_zero_is_the_state_after_the_first_event(repo):
    order = repo.get("order-123", at_version=0)

    assert order._version == 0
    assert order.customer == "Alice"
    assert order.item_count == 0


def test_plain_get_returns_the_latest_writable_state(repo):
    order = repo.get("order-123")

    assert order._version == 7
    assert order.item_count == 10  # 3 + 6 + the last example's pencil
    assert order._is_temporal is False


def test_as_of_returns_the_state_at_the_cutoff(example, repo):
    order = repo.get("order-123", as_of=example.cutoff)

    assert order._version == 3
    assert order.item_count == 3
    assert order._is_temporal is True


def test_raise_on_a_current_aggregate_records_the_event(example, repo):
    order = repo.get("order-123")

    order.add_item("eraser", quantity=1)

    assert order.item_count == 11
    assert [type(event) for event in order._events] == [example.ItemAdded]


def test_raise_on_a_temporal_aggregate_is_rejected(example, repo):
    order_v5 = repo.get("order-123", at_version=5)

    with pytest.raises(IncorrectUsageError, match="read-only"):
        order_v5.raise_(
            example.ItemAdded(order_id="order-123", product="eraser", quantity=1)
        )
    assert order_v5._events == []
    assert order_v5.item_count == 7


def test_at_version_or_as_of_alone_is_accepted(example, repo):
    assert repo.get("order-123", at_version=5)._version == 5
    assert repo.get("order-123", as_of=example.cutoff)._version == 3


def test_at_version_and_as_of_together_are_rejected(example, repo):
    with pytest.raises(IncorrectUsageError):
        repo.get("order-123", at_version=5, as_of=example.cutoff)


def test_at_version_past_the_latest_names_the_latest_version(repo):
    assert repo.get("order-123", at_version=7)._version == 7

    with pytest.raises(ObjectNotFoundError, match="Latest version is 7"):
        repo.get("order-123", at_version=8)


def test_as_of_a_write_time_includes_that_event(repo, write_times):
    assert repo.get("order-123", as_of=write_times[2])._version == 2


def test_as_of_just_before_a_write_excludes_that_event(repo, write_times):
    assert write_times[3] < write_times[4]

    before = write_times[4] - timedelta(microseconds=1)

    assert repo.get("order-123", as_of=before)._version == 3


def test_as_of_without_a_timezone_is_compared_as_utc(repo, write_times):
    naive = write_times[2].replace(tzinfo=None)

    assert repo.get("order-123", as_of=naive)._version == 2


def test_as_of_before_the_first_event_is_not_found(repo, write_times):
    with pytest.raises(ObjectNotFoundError, match="has no events on or before"):
        repo.get("order-123", as_of=write_times[0] - timedelta(seconds=1))


def test_the_read_only_example_prints_the_error(capsys):
    example = load_example("guides/change-state/temporal-queries/001/domain.py")
    example.domain.event_store._adapter.clear()

    assert "Not saved: " in capsys.readouterr().out
    assert example.order_v5.item_count == 7


def test_setting_a_field_on_a_past_state_raises(repo):
    order_v5 = repo.get("order-123", at_version=5)

    with pytest.raises(IncorrectUsageError, match="only an `@apply` method"):
        order_v5.item_count = 100

    assert order_v5.item_count == 7


def test_temporal_get_leaves_the_identity_map_unchanged(repo):
    with UnitOfWork():
        current = repo.get("order-123")
        past = repo.get("order-123", at_version=1)

        assert past is not current
        assert past._version == 1
        assert repo.get("order-123") is current


def test_temporal_get_is_a_new_object_each_time(repo):
    first = repo.get("order-123", at_version=1)
    second = repo.get("order-123", at_version=1)

    assert first is not second
    assert first._version == second._version == 1


@pytest.fixture
def history():
    """Yield the service and API example, and the write time of each event.

    The order ``order-7`` is placed (v0), then gets two pens (v1) and one pad
    (v2). No domain context is open when the example is yielded, so the app's
    ``DomainContextMiddleware`` has to supply one, as it does in production.
    """
    module = load_example("guides/change-state/temporal-queries/002/domain.py")
    with module.domain.domain_context():
        order = module.Order.place("order-7", "Alice")
        order.add_item("pen", quantity=2)
        order.add_item("pad", quantity=1)
        module.domain.repository_for(module.Order).add(order)
        rows = module.domain.event_store._adapter.get_stream_messages(
            "shop::order-order-7"
        )
        times = [row["time"] for row in rows]
    assert len(times) == 3
    yield module, times
    module.domain.event_store._adapter.clear()


@pytest.fixture
def service(history):
    module, _ = history
    with module.domain.domain_context():
        yield module.OrderHistoryService()


def test_the_service_reads_a_past_version(service):
    order = service.at_version("order-7", 1)

    assert order._version == 1
    assert order.item_count == 2


def test_the_service_reads_as_of_a_time(service, history):
    _, times = history

    order = service.as_of("order-7", times[0])

    assert order._version == 0
    assert order.item_count == 0


def test_compare_lists_only_the_fields_that_changed(service):
    assert service.compare("order-7", 1, 2) == {"item_count": {"before": 2, "after": 3}}


def test_compare_of_a_version_with_itself_finds_no_changes(service):
    assert service.compare("order-7", 2, 2) == {}


@pytest.fixture
def client(history):
    module, _ = history
    return TestClient(module.app)


@pytest.mark.fastapi
def test_the_api_returns_the_order_at_a_version(client):
    response = client.get("/orders/order-7/at-version/1")

    assert response.status_code == 200
    assert response.json() == {
        "order_id": "order-7",
        "customer": "Alice",
        "item_count": 2,
        "version": 1,
    }


@pytest.mark.fastapi
def test_the_api_returns_the_order_as_of_a_time(client, history):
    _, times = history
    timestamp = times[1].isoformat().replace("+00:00", "Z")

    response = client.get("/orders/order-7/as-of", params={"timestamp": timestamp})

    assert response.status_code == 200
    assert response.json()["version"] == 1


@pytest.mark.fastapi
@pytest.mark.parametrize(
    "path", ["/orders/order-9/at-version/0", "/orders/order-7/at-version/3"]
)
def test_the_api_returns_404_for_a_missing_state(client, path):
    assert client.get(path).status_code == 404


@pytest.mark.fastapi
def test_the_api_returns_404_before_the_first_event(client, history):
    _, times = history
    early = (times[0] - timedelta(seconds=1)).isoformat()

    response = client.get("/orders/order-7/as-of", params={"timestamp": early})

    assert response.status_code == 404


@pytest.mark.fastapi
def test_the_api_returns_422_for_a_timestamp_it_cannot_parse(client):
    response = client.get("/orders/order-7/as-of", params={"timestamp": "garbage"})

    assert response.status_code == 422


@pytest.mark.fastapi
def test_the_api_returns_422_for_a_timestamp_without_a_timezone(client, history):
    _, times = history
    naive = times[1].replace(tzinfo=None).isoformat()

    response = client.get("/orders/order-7/as-of", params={"timestamp": naive})

    assert response.status_code == 422


@pytest.fixture
def naive_store_times(history, monkeypatch):
    """Make the event store return UTC times without a timezone, as Message DB does."""
    module, _ = history
    store = module.domain.event_store._adapter
    read = store.get_stream_messages

    def read_naive(*args, **kwargs):
        rows = read(*args, **kwargs)
        return [{**row, "time": row["time"].replace(tzinfo=None)} for row in rows]

    monkeypatch.setattr(store, "get_stream_messages", read_naive)


@pytest.mark.fastapi
@pytest.mark.parametrize("hours", [5.5, -8])
def test_the_api_converts_an_offset_to_utc(client, history, naive_store_times, hours):
    _, times = history
    local = times[1].astimezone(timezone(timedelta(hours=hours)))

    response = client.get(
        "/orders/order-7/as-of", params={"timestamp": local.isoformat()}
    )

    assert response.status_code == 200
    assert response.json()["version"] == 1


def test_as_of_ignores_an_offset_when_the_store_returns_naive_times(
    service, history, naive_store_times
):
    _, times = history
    ahead_of_utc = times[0].astimezone(timezone(timedelta(hours=5.5)))

    assert service.as_of("order-7", ahead_of_utc)._version == 2


def _section(path, name):
    text = (DOCS_SRC / path).read_text(encoding="utf-8")
    return text.split(f"[start:{name}]\n")[1].split(f"# --8<-- [end:{name}]")[0]


@pytest.mark.fastapi
def test_the_service_and_api_blocks_run_above_init_in_the_first_block(tmp_path):
    first = _section("guides/change-state/temporal-queries/001/domain.py", "aggregate")
    second = "guides/change-state/temporal-queries/002/domain.py"
    before_init, init, _ = first.partition("domain.init()")
    added = _section(second, "service") + _section(second, "api")
    (tmp_path / "shop.py").write_text(
        before_init + added + init + "\n", encoding="utf-8"
    )

    shop = load_example("shop.py", root=tmp_path)

    with shop.domain.domain_context():
        shop.domain.repository_for(shop.Order).add(shop.Order.place("order-1", "Ann"))
    response = TestClient(shop.app).get("/orders/order-1/at-version/0")
    assert response.status_code == 200
    assert response.json()["customer"] == "Ann"
