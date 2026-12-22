from protean import Domain

# --8<-- [start:direct]
domain = Domain(config={"identity_type": "uuid", "event_processing": "sync"})
# --8<-- [end:direct]

domain.init()
