# --8<-- [start:capabilities]
from protean import Domain
from protean.port.event_store import EventStoreCapabilities

domain = Domain(name="Ordering")
domain.init(traverse=False)

capabilities = domain.event_store.capabilities

checks_versions = EventStoreCapabilities.EXPECTED_VERSION in capabilities  # True
survives_restart = EventStoreCapabilities.DURABLE in capabilities  # False
# --8<-- [end:capabilities]
