from pathlib import Path

from protean.domain import Domain

# The test names the folder uniquely, so the domain name is unique too.
domain = Domain(name=Path(__file__).parent.name)
