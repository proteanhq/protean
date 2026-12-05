import logging
from pathlib import Path

from protean.domain import Domain

_handler = logging.NullHandler()
_handler.set_name("user-handler")
logging.getLogger().addHandler(_handler)
logging.getLogger().setLevel(logging.CRITICAL)

# The test names the folder uniquely, so the domain name is unique too.
domain = Domain(name=Path(__file__).parent.name)
