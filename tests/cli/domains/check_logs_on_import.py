import structlog

from protean import Domain

# Fires when ``protean check`` imports the domain module.
structlog.get_logger("test.leak").warning("LEAKY_LOG_LINE_1329")

domain = Domain(name="LoggingDomain")
