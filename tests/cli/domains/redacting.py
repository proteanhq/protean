from protean import Domain
from protean.utils.logging import get_logger

log = get_logger("redacting_upgrade_domain")
log.info("domain.importing")

domain = Domain(name="Redacting", config={"logging": {"redact": ["password"]}})
