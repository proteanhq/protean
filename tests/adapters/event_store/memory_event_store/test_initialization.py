from protean import Aggregate, Domain
from protean.adapters.event_store.memory import MemoryEventStore


class Account(Aggregate):
    pass


def test_memory_event_store_registers_no_domain_element():
    domain = Domain(name="MemoryStoreRegistry")
    try:
        domain.register(Account)
        domain.init(traverse=False)

        assert isinstance(domain.event_store._adapter, MemoryEventStore)
        # Read the raw records: the public views hide internal elements.
        records = [
            record
            for by_name in domain._domain_registry._elements.values()
            for record in by_name.values()
        ]
        assert "Account" in [record.name for record in records]
        assert [
            record.qualname
            for record in records
            if record.cls.__module__.startswith("protean.adapters.event_store")
        ] == []
    finally:
        domain.close()
