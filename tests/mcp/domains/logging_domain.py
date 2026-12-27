import logging

import structlog

from protean import Domain

structlog.get_logger("mcp_logging").warning("STRUCTLOG_WARNING_2859")
logging.getLogger("mcp_logging").warning("STDLIB_WARNING_2859")
logging.getLogger("mcp_logging").info("STDLIB_INFO_2859")

domain = Domain(name="McpLogging")
