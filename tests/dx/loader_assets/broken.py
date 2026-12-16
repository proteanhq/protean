"""An asset whose module raises after it binds a domain.

The error carries the domain, so a test can check that the loader closed it.
"""

from protean import Domain

domain = Domain(name="Broken")

raise RuntimeError("broken asset", domain)
