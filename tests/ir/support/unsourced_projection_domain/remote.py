"""A projection that ``catalog.LocalImportProjector`` imports inside its handler.

It lives outside ``catalog`` so that no module-level name in ``catalog`` can
resolve it.
"""

from protean import Projection
from protean.fields import auto, field


class RemoteProjection(Projection):
    key: str = auto(identifier=True)
    headline: str | None = field(max_length=50, default=None)
    byline: str | None = field(max_length=50, default=None)
