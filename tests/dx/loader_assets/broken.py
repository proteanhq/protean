"""An asset whose module raises after it binds a domain."""

from protean import Domain

domain = Domain(name="Broken")

raise RuntimeError("broken asset")
