"""The read-only view that queries a projection."""

import logging
from typing import TYPE_CHECKING, Any, Generic, cast, override

from typing_extensions import TypeVar

from protean.core.queryset import ReadOnlyQuerySet
from protean.exceptions import NotSupportedError, ObjectNotFoundError
from protean.fields.resolved import identity_value
from protean.utils.reflection import id_field

if TYPE_CHECKING:
    from protean.core.entity import BaseEntity
    from protean.core.projection import BaseProjection
    from protean.core.repository import BaseRepository
    from protean.domain import Domain
    from protean.infra.cache import Cache

logger = logging.getLogger(__name__)

# Defaults to ``Any`` (PEP 696) so a bare ``ReadView`` annotation stays valid
# under ``disallow_any_generics``. ``TypeVar`` comes from ``typing_extensions``
# because parameter defaults only reached ``typing.TypeVar`` in Python 3.13.
_ProjectionT = TypeVar("_ProjectionT", bound="BaseProjection", default=Any)


class ReadView(Generic[_ProjectionT]):
    """A read-only view of one projection, from ``domain.view_for(ProjectionClass)``.

    The view has no ``add()``, ``update()``, ``delete()`` or ``_dao``.

    On a database-backed projection every method works. On a cache-backed
    projection, ``query`` and ``find_by()`` raise ``NotSupportedError``. A cache
    is a key-value store and cannot filter by field.

    Args:
        domain: The domain that registers the projection.
        projection_cls: The projection class to read.
    """

    def __init__(
        self,
        domain: "Domain",
        projection_cls: type[_ProjectionT],
    ) -> None:
        self._domain = domain
        self._projection_cls = projection_cls
        self._is_cache_backed: bool = bool(projection_cls.meta_.cache)

    @override
    def __repr__(self) -> str:
        backend = "cache" if self._is_cache_backed else "database"
        return f"<ReadView for {self._projection_cls.__name__} ({backend})>"

    def _repo(self) -> "BaseRepository":
        return self._domain.databases.repository_for(self._projection_cls)

    def _cache(self) -> "Cache":
        return self._domain.caches.cache_for(self._projection_cls)

    @property
    def query(self) -> "ReadOnlyQuerySet":
        """Return a ``ReadOnlyQuerySet`` that filters, orders and paginates the records.

        Raises:
            NotSupportedError: The projection is cache-backed.
        """
        if self._is_cache_backed:
            raise NotSupportedError(
                f"Querying with filters is not supported for cache-backed "
                f"projection `{self._projection_cls.__name__}`. "
                f"Use get() for key-based lookups."
            )
        repo = self._domain.databases.repository_for(self._projection_cls)
        # ``QuerySet`` is typed against ``type[BaseEntity]`` but operates on any
        # persistable ``Element`` (both entities and projections share the same
        # ``meta_``/reflection surface). Cast until that public signature is
        # widened to accept projections.
        return ReadOnlyQuerySet(
            repo._dao,
            self._domain,
            cast("type[BaseEntity]", self._projection_cls),
        )

    def get(self, identifier: Any) -> _ProjectionT:
        """Return the projection record with ``identifier``.

        ``identifier`` may be the text form of a ``UUID`` identity, or of an
        added ``id`` on an ``integer`` domain.

        Raises:
            ObjectNotFoundError: No record has ``identifier``.
            ValidationError: The identifier field holds a ``UUID`` and
                ``identifier`` is not a UUID, or it is the added ``id`` on an
                ``integer`` domain and ``identifier`` is neither an ``int`` nor
                digit text. ``None`` does not raise it.
        """
        if self._is_cache_backed:
            cache = self._cache()
            # The key holds the text of the identity the projection holds.
            identifier = identity_value(id_field(self._projection_cls), identifier)
            result = cache.get(cache.key_for(self._projection_cls, identifier))
            if result is None:
                raise ObjectNotFoundError(
                    f"`{self._projection_cls.__name__}` object with identifier "
                    f"{identifier} does not exist."
                )
            return cast(_ProjectionT, result)
        else:
            # ``DAO.get`` is typed to return ``BaseEntity``. For a projection's
            # repository, it returns the projection instance.
            return cast(_ProjectionT, self._repo()._dao.get(identifier))

    def find_by(self, **kwargs: Any) -> _ProjectionT:
        """Return the one projection record that matches the field values in ``kwargs``.

        Raises:
            ObjectNotFoundError: No record matches.
            TooManyObjectsError: More than one record matches.
            NotSupportedError: The projection is cache-backed.
        """
        if self._is_cache_backed:
            raise NotSupportedError(
                f"find_by() is not supported for cache-backed "
                f"projection `{self._projection_cls.__name__}`. "
                f"Use get() for key-based lookups."
            )
        # ``DAO.find_by`` is typed to return ``BaseEntity``. For a projection's
        # repository, it returns the projection instance.
        return cast(_ProjectionT, self._repo()._dao.find_by(**kwargs))

    def count(self) -> int:
        """Return the total number of projection records.

        Raises:
            NotSupportedError: The projection is cache-backed and its cache
                does not support ``CacheCapabilities.PATTERN_MATCH``.
        """
        if self._is_cache_backed:
            cache = self._cache()
            return cache.count(cache.pattern_for(self._projection_cls))
        else:
            return self.query.count()

    def exists(self, identifier: Any) -> bool:
        """Return ``True`` if a record with *identifier* exists.

        Raises:
            ValidationError: ``get()`` raises it for *identifier*.
        """
        try:
            self.get(identifier)
            return True
        except ObjectNotFoundError:
            return False
