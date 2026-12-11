"""The SQLite DAO keys its OCC trace and the outbox by the right schema name."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.database_model import BaseDatabaseModel
from protean.fields import String
from protean.utils import occ_trace
from tests.shared import provider_adapter

pytestmark = pytest.mark.sqlite


class Subscriber(BaseAggregate):
    email = String(max_length=100)


class SubscriberModel(BaseDatabaseModel):
    pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Subscriber)
    test_domain.register(
        SubscriberModel, part_of=Subscriber, schema_name="crm_subscribers"
    )
    test_domain.init(traverse=False)

    provider = provider_adapter(test_domain, "default")
    provider.create_schema()
    yield
    provider.drop_schema()


def test_the_occ_trace_stream_is_keyed_by_the_model_schema_name(test_domain):
    repo = test_domain.repository_for(Subscriber)
    subscriber = Subscriber(email="jane@example.com")
    repo.add(subscriber)
    loaded = repo.get(subscriber.id)

    with occ_trace.capture() as events:
        loaded.email = "jane@example.org"
        repo._dao.save(loaded)
        recorded = list(events)

    assert [(e["stream"], e["outcome"]) for e in recorded] == [
        (f"crm_subscribers:{subscriber.id}", "committed")
    ]


def test_the_outbox_keeps_its_own_schema_name(test_domain):
    assert test_domain._get_outbox_repo("default")._dao.schema_name == "outbox"
