"""The event-sourced repository base class and the factory that registers one."""

import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar, Self, cast, override

from protean.core.aggregate import Aggregate, _reject_save_inside_atomic_change
from protean.core.unit_of_work import UnitOfWork, _reject_add_of
from protean.exceptions import (
    IncorrectUsageError,
    NotSupportedError,
    ObjectNotFoundError,
)
from protean.fields.resolved import identity_value
from protean.utils import DomainObjects, _check_part_of_kind, _derive_element_class
from protean.utils.container import Element, OptionsMixin
from protean.utils.globals import current_uow
from protean.utils.reflection import id_field
from protean.utils.telemetry import set_span_error

if TYPE_CHECKING:
    from protean.domain import Domain

logger = logging.getLogger(__name__)


def _raise_fact_event_if_enabled(aggregate: Aggregate) -> None:
    if not aggregate.meta_.fact_events:
        return
    payload = aggregate.to_dict()
    payload.pop("_version", None)
    aggregate.raise_(aggregate._fact_event_cls.from_dict(payload, rebuild=True))


class EventSourcedRepository(Element, OptionsMixin):
    """Base class for repositories of event-sourced aggregates.

    An event-sourced repository loads an aggregate from its event stream.
    ``add()`` hands the aggregate's events to the Unit of Work, which appends
    them to the event store on commit. ``part_of`` must name an event-sourced
    aggregate.

    Args:
        domain: The domain whose event store the repository uses.
    """

    element_type = DomainObjects.EVENT_SOURCED_REPOSITORY

    if TYPE_CHECKING:

        @override
        def __init_subclass__(
            cls,
            *,
            domain: "Domain | None" = None,
            abstract: bool = False,
            part_of: type | str | None = None,
            suppress_checks: tuple[str, ...] = (),
            deprecated: "str | dict[str, str] | None" = None,
        ) -> None: ...

    _default_options: ClassVar[list[tuple[str, Any]]] = [
        ("abstract", False),
        ("part_of", None),
        ("suppress_checks", ()),
    ]

    @override
    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        if cls is EventSourcedRepository:
            raise NotSupportedError("EventSourcedRepository cannot be instantiated")
        return super().__new__(cls)

    def __init__(self, domain: "Domain") -> None:
        self._domain = domain

    def add(self, aggregate: Aggregate) -> None:
        """Track ``aggregate`` so that the Unit of Work appends its events on commit.

        An aggregate without events is left out. Outside a Unit of Work,
        ``add()`` starts one and commits it before returning. When the
        aggregate declares fact events, ``add()`` first raises one with the
        aggregate's state.

        Raises:
            IncorrectUsageError: ``aggregate`` is inside an open
                ``atomic_change`` block, or inside a ``post`` invariant that
                runs when such a block ends. No event is stored.
            TransactionError: The active Unit of Work started in another
                domain, or no Unit of Work is active and another domain's
                context is. No event is stored.
        """
        tracer = self._domain.tracer

        with tracer.start_as_current_span(
            "protean.repository.add",
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            span.set_attribute(
                "protean.aggregate.type",
                aggregate.__class__.__name__ if aggregate else "",
            )
            span.set_attribute("protean.repository.kind", "event_sourced")
            span.set_attribute(
                "protean.provider",
                self._domain.event_store._adapter.__class__.__name__,
            )

            try:
                self._do_add(aggregate)
            except Exception as exc:
                set_span_error(span, exc)
                raise

    def _do_add(self, aggregate: Aggregate) -> None:
        if aggregate is None:
            raise IncorrectUsageError("Aggregate object to persist is invalid")

        _reject_add_of(self._domain)
        _reject_save_inside_atomic_change(aggregate)

        if len(aggregate._events) > 0:
            # Command and event handlers run inside a Unit of Work, so one in
            # progress is the active session. A call outside one gets its own
            # Unit of Work, committed below.
            own_current_uow: UnitOfWork | None = None
            if not (current_uow and current_uow.in_progress):
                own_current_uow = UnitOfWork()
                own_current_uow.start()

            # ``uow`` is never None. Without a Unit of Work in progress, the
            # code above starts ``own_current_uow``.
            uow = current_uow or own_current_uow
            assert uow is not None

            try:
                _raise_fact_event_if_enabled(aggregate)

                uow._add_to_identity_map(aggregate, saved=True)

                if own_current_uow:
                    own_current_uow.commit()
            except Exception:
                # A ``@computed`` method can raise while the fact event is
                # built, and a commit can raise ``ExpectedVersionError``. The
                # rollback leaves no Unit of Work in progress and no session
                # lock held. A caller's Unit of Work is left to the caller.
                if own_current_uow and own_current_uow.in_progress:
                    own_current_uow.rollback()
                raise

    def get(
        self,
        identifier: str,
        *,
        at_version: int | None = None,
        as_of: datetime | None = None,
    ) -> Any:
        """Load an aggregate from its event stream.

        ``get()`` returns the latest version. With ``at_version`` or ``as_of``,
        ``get()`` runs a temporal query. A temporal query rebuilds the aggregate
        at an earlier point. The two arguments are mutually exclusive. A
        temporal aggregate is read-only, and calling ``raise_()`` on it raises
        ``IncorrectUsageError``.

        When the current Unit of Work already holds the aggregate, ``get()``
        returns that same object. A temporal query always loads from the
        event store.

        Args:
            identifier: The aggregate's identifier. The text form of a
                ``UUID`` identity, or of an added ``id`` on an ``integer``
                domain, finds the same aggregate.
            at_version: The version to rebuild, counted from 0. Version 0 is
                the state after the first event.
            as_of: The timestamp to rebuild at. Only events written on or
                before ``as_of`` apply.

        Raises:
            ObjectNotFoundError: When no stream with ``identifier`` exists,
                when the requested version or time has no events, or when a
                position the load replays is missing because
                ``protean eventstore prune`` deleted it.
            IncorrectUsageError: When both ``at_version`` and ``as_of`` are given,
                or when the domain has no event store configured.
            ValidationError: When the rebuilt aggregate fails a field check or a
                ``post`` invariant. Also raised when the identifier field holds
                a ``UUID`` and ``identifier`` is not a UUID, or when it is the
                added ``id`` on an ``integer`` domain and ``identifier`` is
                neither an ``int`` nor digit text. ``None`` does not raise it.
            TransactionError: When the active Unit of Work started in another
                domain.
        """
        tracer = self._domain.tracer

        with tracer.start_as_current_span(
            "protean.repository.get",
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            span.set_attribute("protean.aggregate.type", self.meta_.part_of.__name__)
            span.set_attribute("protean.repository.kind", "event_sourced")
            span.set_attribute(
                "protean.provider",
                self._domain.event_store._adapter.__class__.__name__,
            )

            try:
                return self._do_get(identifier, at_version=at_version, as_of=as_of)
            except Exception as exc:
                set_span_error(span, exc)
                raise

    def get_or_none(
        self,
        identifier: str,
        *,
        at_version: int | None = None,
        as_of: datetime | None = None,
    ) -> Any | None:
        """Load an aggregate as ``get()`` does, and return None when it is not found.

        It takes the same arguments as ``get()``. It follows the rules of
        ``get()`` for the Unit of Work and for temporal queries. It returns
        None whenever ``get()`` raises ``ObjectNotFoundError``. Every other
        error propagates.
        """
        tracer = self._domain.tracer

        with tracer.start_as_current_span(
            "protean.repository.get_or_none",
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            span.set_attribute("protean.aggregate.type", self.meta_.part_of.__name__)
            span.set_attribute("protean.repository.kind", "event_sourced")
            span.set_attribute(
                "protean.provider",
                self._domain.event_store._adapter.__class__.__name__,
            )

            try:
                return self._do_get(identifier, at_version=at_version, as_of=as_of)
            except ObjectNotFoundError:
                return None
            except Exception as exc:
                set_span_error(span, exc)
                raise

    def _do_get(
        self,
        identifier: str,
        *,
        at_version: int | None = None,
        as_of: datetime | None = None,
    ) -> Any:
        if at_version is not None and as_of is not None:
            raise IncorrectUsageError(
                "Cannot specify both `at_version` and `as_of`; "
                "they are mutually exclusive."
            )

        if current_uow:
            current_uow._reject_work_of(self._domain)

        is_temporal = at_version is not None or as_of is not None

        # The unit of work keys an aggregate by the identity it holds, so text
        # finds the aggregate loaded with a ``UUID`` identity.
        identifier = identity_value(id_field(self.meta_.part_of), identifier)

        if not is_temporal and current_uow:
            tracked = current_uow._tracked_instance(self.meta_.part_of, identifier)
            if tracked is not None:
                return tracked

        store = self._domain.event_store
        if store._adapter is None:
            raise IncorrectUsageError("Event store is not configured")

        aggregate = store.load_aggregate(
            self.meta_.part_of,
            identifier,
            at_version=at_version,
            as_of=as_of,
        )

        if not aggregate:
            raise ObjectNotFoundError(
                f"`{self.meta_.part_of.__name__}` object with identifier {identifier} "
                f"does not exist."
            )

        aggregate._event_position = aggregate._version

        if is_temporal:
            aggregate._is_temporal = True
        elif current_uow:
            current_uow._add_to_identity_map(aggregate)

        return aggregate


def event_sourced_repository_factory[T](
    element_cls: type[T], domain: Any, **opts: Any
) -> type[T]:
    """Build an event-sourced repository class from ``element_cls`` and its options."""
    element_cls = _derive_element_class(element_cls, EventSourcedRepository, **opts)

    # The element metaclass injects ``meta_``, which the unbound TypeVar does
    # not show. The cast lets mypy and pyright see it.
    repository_cls = cast("type[EventSourcedRepository]", element_cls)

    if not repository_cls.meta_.part_of:
        raise IncorrectUsageError(
            f"Repository `{element_cls.__name__}` should be associated with an Aggregate"
        )

    _check_part_of_kind(repository_cls)

    # A string ``part_of`` is checked once the resolver resolves it.
    if not isinstance(repository_cls.meta_.part_of, str):
        check_event_sourced_part_of(repository_cls)

    return element_cls


def check_event_sourced_part_of(repository_cls: Any) -> None:
    """Raise ``IncorrectUsageError`` when ``part_of`` is not an event-sourced aggregate."""
    if not repository_cls.meta_.part_of.meta_.is_event_sourced:
        raise IncorrectUsageError(
            f"Repository `{repository_cls.__name__}` can only be associated with an Event Sourced Aggregate"
        )
