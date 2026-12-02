from protean import Index
from protean.core.aggregate import BaseAggregate
from protean.fields import String


def test_memory_adapter_persists_and_queries_with_indexes_declared(test_domain):
    """Only SQL adapters render indexes as DDL, so the memory store ignores a non-unique index.

    The memory store enforces a unique index. ``test_memory_unique_index_enforcement.py``
    tests that.
    """

    @test_domain.aggregate(indexes=[Index("status"), Index("ref", unique=True)])
    class Job(BaseAggregate):
        ref = String(max_length=20, identifier=True)
        status = String(max_length=20)

    test_domain.init(traverse=False)

    repo = test_domain.repository_for(Job)
    repo.add(Job(ref="J1", status="pending"))
    repo.add(Job(ref="J2", status="done"))

    assert repo.get("J1").status == "pending"
    matched = repo.query.filter(status="pending").all().items
    assert len(matched) == 1
    assert matched[0].ref == "J1"
