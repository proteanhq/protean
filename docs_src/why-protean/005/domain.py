from protean import Domain

# --8<-- [start:in_memory]
domain = Domain()
# In-memory database, in-memory broker, in-memory cache
# No Docker, no services, no configuration files
# --8<-- [end:in_memory]

domain.init()
