"""The health records that the adapter ports share."""

from typing import TypedDict

__all__ = [
    "PoolStats",
]


class PoolStats(TypedDict):
    """The state of an adapter's connection pool.

    `CacheHealth`, `DatabaseHealth` and `EventStoreHealth` carry one in
    `pool`, or `None` for an adapter without a pool.
    """

    size: int
    """Connections the pool holds open, idle or in use."""

    checked_out: int
    """Connections a caller is using now."""

    overflow: int
    """Connections opened past `size`, up to the pool's overflow limit."""

    checked_in: int
    """Idle connections waiting in the pool."""
