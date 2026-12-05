import structlog

from protean import Domain

# Fires when ``protean events catalog`` imports the domain module.
structlog.get_logger("test.leak").warning("LEAKY_CATALOG_LOG_1394")

domain = Domain(name="LoggingDomain")
