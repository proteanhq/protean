"""The command processor that ``Domain.process()`` calls."""

from __future__ import annotations

import logging
import time
from contextlib import AbstractContextManager, nullcontext
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, NamedTuple, TypeGuard
from uuid import uuid4

from protean.core.command import Command
from protean.core.command_handler import (
    CommandHandler,
    derive_command_stream_category,
)
from protean.core.unit_of_work import (
    UnitOfWork,
    _uow_stack,
    run_after_commit,
)
from protean.domain.outbox_setting import refuse_async_command_without_outbox
from protean.exceptions import (
    CommandExpiredError,
    DuplicateCommandError,
    IncorrectUsageError,
    ValidationError,
)
from protean.integrations.logging import (
    SECURITY_EVENT_VALIDATION_FAILED,
    log_security_event,
)
from protean.utils import DomainObjects, Processing, fqn
from protean.utils.eventing import (
    DomainMeta,
    Message,
    MessageEnvelope,
    MessageHeaders,
    Metadata,
    ensure_utc,
    new_correlation_id,
)
from protean.utils.globals import _domain_context_stack, g
from protean.utils.idempotency import ACCEPTED, SUCCESS
from protean.utils.outbox import backfill_suffix_from_config
from protean.utils.processing import current_priority, processing_priority
from protean.utils.reflection import id_field
from protean.utils.telemetry import (
    extract_context_from_traceparent,
    get_domain_metrics,
    inject_traceparent_from_context,
    set_span_error,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from protean.domain import Domain
    from protean.server.subscription.planned import PlannedSubscription
    from protean.utils.idempotency import IdempotencyStore

logger = logging.getLogger(__name__)


def resolve_deadline(
    deadline: datetime | None,
    timeout: timedelta | None,
    now: datetime | None = None,
) -> datetime | None:
    """Return an absolute UTC deadline from ``deadline`` or ``timeout``, or ``None``.

    Pass at most one of ``deadline`` and ``timeout``. A ``timeout`` becomes
    ``now + timeout``, so queue delays do not extend it. ``now`` defaults to the
    current UTC time. Domain callers pass ``domain.clock.now()``, so an injected
    clock sets the deadline. A naive ``deadline`` is taken as UTC.
    """
    if deadline is not None and timeout is not None:
        raise IncorrectUsageError("Specify either `deadline` or `timeout`, not both.")

    if timeout is not None:
        if not isinstance(timeout, timedelta):
            raise IncorrectUsageError("`timeout` must be a `datetime.timedelta`.")
        reference = ensure_utc(now) if now is not None else datetime.now(UTC)
        return reference + timeout

    if deadline is not None:
        if not isinstance(deadline, datetime):
            raise IncorrectUsageError("`deadline` must be a `datetime.datetime`.")
        return ensure_utc(deadline)

    return None


def coerce_timeout(value: Any) -> timedelta:
    """Return a configured timeout, given in seconds or as a timedelta, as a timedelta.

    Raises:
        IncorrectUsageError: If ``value`` is neither a number nor a timedelta.
    """
    if isinstance(value, timedelta):
        return value
    # ``bool`` subclasses ``int``, so ``True`` would otherwise pass as one second.
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return timedelta(seconds=value)
    raise IncorrectUsageError(
        f"timeout must be a number of seconds or a `datetime.timedelta`, got {value!r}"
    )


# ``accepted`` marks a command stored for a worker, ``success`` a handled one.
# Either status answers a repeat submission of the key.
_SUBMITTED_STATUSES = frozenset({ACCEPTED, SUCCESS})


def _is_submitted(record: dict[str, Any] | None) -> TypeGuard[dict[str, Any]]:
    return record is not None and record.get("status") in _SUBMITTED_STATUSES


def _check_idempotency_key(store: IdempotencyStore, key: str) -> dict[str, Any] | None:
    """Return the recorded outcome for ``key``, or ``None`` if it has none.

    A key recorded earlier in the active transaction counts as a success,
    though it reaches the store only when that transaction commits.
    """
    outer_uow = _uow_stack.top
    if outer_uow is not None and key in outer_uow._pending_idempotency_results:
        return {
            "status": SUCCESS,
            "result": outer_uow._pending_idempotency_results[key],
        }
    return store.check(key)


def _record_after_commit(
    record: Callable[[str, Any], None], key: str, result: Any
) -> None:
    # Record the key once the write is durable. Inside an outer UnitOfWork, a
    # later failure rolls this command's write back, and a key recorded now
    # would make the outer retry skip the command.
    outer_uow = _uow_stack.top
    if outer_uow is not None:
        outer_uow._pending_idempotency_results[key] = result
    run_after_commit(lambda: record(key, result))


def _record_async_idempotency(
    store: IdempotencyStore, key: str | None, position: int | None
) -> None:
    """Record ``key`` as ``accepted``, with ``position`` as its result.

    The status differs from ``success``, so the command's subscription still
    runs the handler for the command. A position of ``None`` means the event
    store holds the command until the active unit of work commits, so the key
    is recorded after that commit. A rollback leaves the key unrecorded, and a
    retry stores the command again.
    """
    if not key or not store.is_active:
        return
    if position is None:
        _record_after_commit(store.record_accepted, key, position)
        return
    store.record_accepted(key, position)


def raise_if_expired(
    headers: MessageHeaders | None, command_type: str, metrics: Any = None
) -> None:
    """Raise :class:`CommandExpiredError` when the command deadline has passed.

    With ``metrics`` given, it first adds one to the ``command_expired``
    counter.
    """
    if headers is not None and headers.deadline is not None and headers.is_expired():
        if metrics is not None:
            metrics.command_expired.add(1, {"command_type": command_type})
        raise CommandExpiredError(
            f"Command `{command_type}` expired at deadline "
            f"{headers.deadline.isoformat()}",
            command_type=command_type,
            deadline=headers.deadline,
        )


class _CommandLineage(NamedTuple):
    """Lineage a command takes from its caller and from the message in context.

    The origin stream and causation ID come only from the message in context.
    The correlation ID and deadline come from the caller when given, and
    otherwise from that message. When the correlation ID is still ``None``,
    ``enrich`` later takes it from the request header or generates one.
    """

    origin_stream: str | None
    correlation_id: str | None
    causation_id: str | None
    deadline: datetime | None


def _stream_identifier(command: Command) -> Any:
    """Return the identity value that names the command's stream, or a fresh UUID4."""
    identity_field = id_field(command)
    if identity_field is not None and identity_field.field_name is not None:
        return getattr(command, identity_field.field_name)
    return str(uuid4())


def _inherit_lineage(
    correlation_id: str | None, deadline: datetime | None
) -> _CommandLineage:
    """Take the lineage of a new command from the message in context.

    The origin stream comes only from an event. A ``correlation_id`` and
    ``deadline`` from the caller take precedence over the inherited ones.
    """
    origin_stream = None
    inherited_correlation_id = correlation_id
    causation_id = None

    if hasattr(g, "message_in_context"):
        msg_ctx = g.message_in_context
        if msg_ctx.metadata.domain.kind == "EVENT":
            origin_stream = msg_ctx.metadata.headers.stream
        if inherited_correlation_id is None and msg_ctx.metadata.domain:
            inherited_correlation_id = msg_ctx.metadata.domain.correlation_id
        if msg_ctx.metadata.headers:
            causation_id = msg_ctx.metadata.headers.id
            if deadline is None and msg_ctx.metadata.headers.deadline:
                deadline = msg_ctx.metadata.headers.deadline

    return _CommandLineage(
        origin_stream, inherited_correlation_id, causation_id, deadline
    )


def _root_correlation_id(correlation_id: str | None) -> str:
    # The HTTP middleware sets ``request_correlation_id`` from the request header.
    if correlation_id is None and hasattr(g, "request_correlation_id"):
        correlation_id = g.request_correlation_id

    if correlation_id is None:
        correlation_id = new_correlation_id()

    return correlation_id


def _command_fqn(command: Command) -> str | None:
    command_fqn: str | None = None
    if command._metadata.domain:
        command_fqn = command._metadata.domain.fqn
    elif hasattr(command._metadata, "fqn"):
        command_fqn = command._metadata.fqn
    return command_fqn


def _apply_command_enrichers(
    enrichers: list[Callable[..., Any]],
    command: Command,
    metadata: Metadata,
) -> Metadata:
    """Return ``metadata`` with the enrichers' output merged into its extensions.

    Returns ``metadata`` itself when the merged extensions are empty.
    """
    extensions = dict(metadata.extensions)
    for enricher in enrichers:
        result = enricher(command)
        if result:
            extensions.update(result)
    if not extensions:
        return metadata
    return Metadata(
        headers=metadata.headers,
        envelope=metadata.envelope,
        domain=metadata.domain,
        event_store=metadata.event_store,
        extensions=extensions,
    )


def _parent_trace_context(command: Any) -> Any:
    if command._metadata and command._metadata.headers:
        return extract_context_from_traceparent(command._metadata.headers.traceparent)
    return None


def _resolve_asynchronous(domain: Domain, asynchronous: bool | None) -> bool:
    if asynchronous is None:
        return bool(domain.config["command_processing"] == Processing.ASYNC.value)
    return asynchronous


def _assert_command_registered(domain: Domain, command: Any) -> None:
    if (
        fqn(command.__class__)
        not in domain.registry._elements[DomainObjects.COMMAND.value]
    ):
        raise IncorrectUsageError(
            f"Element {command.__class__.__name__} is not registered in domain {domain.name}"
        )


def _find_processed_result(
    store: IdempotencyStore, idempotency_key: str, raise_on_duplicate: bool
) -> tuple[bool, Any]:
    """Return ``(True, cached_result)`` when ``idempotency_key`` is submitted.

    A key is submitted when its entry is ``accepted`` or ``success``. Returns
    ``(False, None)`` otherwise.

    Raises:
        DuplicateCommandError: If the key is submitted and
            ``raise_on_duplicate`` is set.
    """
    existing = _check_idempotency_key(store, idempotency_key)
    if not _is_submitted(existing):
        return False, None
    cached_result = existing.get("result")
    if raise_on_duplicate:
        raise DuplicateCommandError(
            f"Command with idempotency key '{idempotency_key}' "
            f"has already been processed",
            original_result=cached_result,
        )
    return True, cached_result


def _set_command_span_attributes(span: Any, cmd_meta: Metadata) -> None:
    if cmd_meta.headers:
        span.set_attribute("protean.command.id", str(cmd_meta.headers.id))
        span.set_attribute("protean.stream", cmd_meta.headers.stream or "")
    if cmd_meta.domain and cmd_meta.domain.correlation_id:
        span.set_attribute("protean.correlation_id", cmd_meta.domain.correlation_id)


class CommandProcessor:
    """Enrich, deduplicate and dispatch the commands of one domain.

    ``Domain.__init__()`` creates one per domain. ``Domain.process()`` calls it.
    """

    def __init__(self, domain: Domain) -> None:
        self._domain = domain
        # The subscription the engine builds on each command stream category.
        self._subscriptions: dict[str, PlannedSubscription] = {}

    def forget_subscription_types(self) -> None:
        """Resolve each command subscription's type again on its next use."""
        self._subscriptions.clear()

    def _default_deadline_for(self, command: Command) -> datetime | None:
        """Return the default deadline for ``command``, or ``None`` when none is set.

        The ``timeout`` option of the command's handler takes precedence over the
        domain's ``command_default_timeout`` config.
        """
        timeout = None
        handler = self.handler_for(command)
        if handler is not None:
            timeout = getattr(handler.meta_, "timeout", None)
        if timeout is None:
            timeout = self._domain.config.get("command_default_timeout")
        if timeout is None:
            return None
        return resolve_deadline(
            None, coerce_timeout(timeout), now=self._domain.clock.now()
        )

    def enrich(
        self,
        command: Command,
        asynchronous: bool,
        idempotency_key: str | None = None,
        priority: int = 0,
        correlation_id: str | None = None,
        deadline: datetime | None = None,
    ) -> Command:
        """Return a copy of ``command`` with headers, lineage and enricher metadata."""
        tracer = self._domain.tracer
        with tracer.start_as_current_span("protean.command.enrich") as span:
            span.set_attribute("protean.command.type", command.__class__.__type__)

            identifier = _stream_identifier(command)

            stream = (
                f"{command.meta_.part_of.meta_.stream_category}:command-{identifier}"
            )

            lineage = _inherit_lineage(correlation_id, deadline)
            deadline = lineage.deadline

            if deadline is None:
                deadline = self._default_deadline_for(command)

            resolved_correlation_id = _root_correlation_id(lineage.correlation_id)

            # Store the resolved correlation ID so the HTTP middleware can
            # reflect it in the response header (even when auto-generated).
            g.used_correlation_id = resolved_correlation_id

            # Downstream handlers continue the distributed trace from this header.
            traceparent = inject_traceparent_from_context()

            headers = MessageHeaders(
                id=str(uuid4()),
                type=command.__class__.__type__,
                stream=stream,
                time=command._metadata.headers.time
                if (command._metadata.headers and command._metadata.headers.time)
                else None,
                traceparent=traceparent,
                idempotency_key=idempotency_key,
                deadline=deadline,
            )

            envelope = MessageEnvelope.build(command.payload)

            domain_meta = DomainMeta(
                fqn=_command_fqn(command),
                kind="COMMAND",
                origin_stream=lineage.origin_stream,
                version=command._metadata.domain.version
                if command._metadata.domain
                else getattr(command._metadata, "version", 1),
                stream_category=derive_command_stream_category(command.meta_.part_of),
                sequence_id=None,
                asynchronous=asynchronous,
                priority=priority,
                correlation_id=resolved_correlation_id,
                causation_id=lineage.causation_id,
            )

            metadata = Metadata(
                headers=headers,
                envelope=envelope,
                domain=domain_meta,
            )

            if self._domain._command_enrichers:
                metadata = _apply_command_enrichers(
                    self._domain._command_enrichers, command, metadata
                )

            command_with_metadata = command.__class__._rebuild_from_values(
                **command._live_values(),
                _metadata=metadata,
            )

            return command_with_metadata

    def process(
        self,
        command: Any,
        asynchronous: bool | None = None,
        idempotency_key: str | None = None,
        raise_on_duplicate: bool = False,
        priority: int | None = None,
        correlation_id: str | None = None,
        deadline: datetime | None = None,
        timeout: timedelta | None = None,
    ) -> Any | None:
        """Store a command in the event store and handle it now or later.

        The command is handled synchronously when ``asynchronous`` is ``False``
        or when the ``command_processing`` config is ``"sync"``. Otherwise the
        engine handles it later. When the engine reads the command from the
        broker, the command also goes through the outbox. Its row is saved with
        the active unit of work, so a rollback means it is never handled.

        With ``command_processing`` set to ``"sync"``, Protean defers an
        asynchronous command that a caller processes inside an active unit of
        work. A handler, a ``@use_case`` method, a ``with UnitOfWork():`` block
        and an explicit ``UnitOfWork.start()`` each run in a unit of work.
        Protean stores a deferred command at once. It handles the command in a
        unit of work of its own, after the caller's unit of work commits. When
        the deferred command fails, the caller's commit raises
        ``TransactionError``. A deadline that passed before the commit is one
        such failure. When the caller rolls back, the command never runs. The
        memory and Message DB stores write outside the unit of work, and so
        does a SQL store on its own database. With those stores, the command
        stays stored and unhandled. A SQL store that shares the ``default``
        database writes inside the unit of work. The rollback then discards the
        command too.

        Args:
            command: An instance of a ``Command`` subclass.
            asynchronous: Whether to handle the command later. Defaults to the
                ``command_processing`` config.
            idempotency_key: Key for deduplicating submissions. When the
                idempotency store already holds a success for this key, or
                holds it as ``accepted`` for a worker, the cached result is
                returned and the command is not stored again.
            raise_on_duplicate: Raise ``DuplicateCommandError`` on a duplicate
                key, instead of returning the cached result.
            priority: Processing priority for the events this command produces.
                Use ``Priority`` values from ``protean.utils.processing``.
                Defaults to the current ``processing_priority()`` context, or
                ``Priority.NORMAL``.
            correlation_id: Correlation ID carried by every command and event
                in the causal chain. A new UUID is generated when omitted.
            deadline: Absolute time after which the command must not run.
                Passed on to downstream commands in the same causal chain.
            timeout: Relative deadline, converted to ``now + timeout`` on
                submission.

        Returns:
            The command handler's return value when the command is handled
            synchronously. ``None`` when the command is deferred, and for a
            repeat of a deferred command's idempotency key in the same unit of
            work. Otherwise, the command's position in the event store, or
            ``None`` when the store holds the command until the active unit
            of work commits.

        Raises:
            DuplicateCommandError: If ``raise_on_duplicate`` is ``True`` and the
                idempotency key was already processed or accepted for a worker.
            ConfigurationError: If the command is asynchronous, its
                subscription is a stream subscription and the outbox is off.
                Nothing is stored.
            CommandExpiredError: If the deadline has passed when a synchronous
                handler is about to run.
            ValidationError: If the command goes through the outbox and its
                ``sequential_by`` value cannot name a partition. Nothing is
                stored.
            TransactionError: If the command goes through the outbox, no unit
                of work is active, and its outbox row cannot be saved. The
                command is then stored and never handled. After the commit of
                another domain's unit of work, this failure is only logged, as
                ``uow.queued_commands_lost``.
        """
        domain = self._domain
        tracer = domain.tracer
        metrics = get_domain_metrics(domain)
        command_type = command.__class__.__type__
        process_start = time.monotonic()

        # Only the FastAPI middleware installs this list, for its wide event.
        http_commands = g.get("_http_commands_dispatched")
        if isinstance(http_commands, list):
            http_commands.append(command_type)

        parent_ctx = _parent_trace_context(command)

        with tracer.start_as_current_span(
            "protean.command.process",
            context=parent_ctx,
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            span.set_attribute("protean.command.type", command.__class__.__type__)

            asynchronous = _resolve_asynchronous(domain, asynchronous)

            _assert_command_registered(domain, command)

            if asynchronous:
                self._assert_reaches_handler(command)

            store = domain.idempotency_store
            if idempotency_key and store.is_active:
                is_duplicate, cached_result = _find_processed_result(
                    store, idempotency_key, raise_on_duplicate
                )
                if is_duplicate:
                    return cached_result

            resolved_priority = priority if priority is not None else current_priority()

            resolved_deadline = resolve_deadline(
                deadline, timeout, now=domain.clock.now()
            )

            will_handle_sync = self._handles_in_process(asynchronous)

            handler_class = self.handler_for(command) if will_handle_sync else None

            # A command handled in this process is stored as not asynchronous,
            # so the engine's command subscription skips it instead of handling
            # it a second time. An asynchronous command with no local handler
            # keeps its flag, so a worker that has the handler still runs it.
            command_with_metadata = self.enrich(
                command,
                asynchronous and handler_class is None,
                idempotency_key=idempotency_key,
                priority=resolved_priority,
                correlation_id=correlation_id,
                deadline=resolved_deadline,
            )

            cmd_meta = command_with_metadata._metadata
            _set_command_span_attributes(span, cmd_meta)

            # An expired command that this process handles is rejected here,
            # before it is stored. The engine checks an async command at run
            # time, after any queue delay.
            if will_handle_sync:
                raise_if_expired(cmd_meta.headers, command_type, metrics)

            if handler_class is None:
                return self._leave_to_engine(
                    command_with_metadata, idempotency_key, process_start
                )

            domain._require_event_store().append(command_with_metadata)

            # `asynchronous=True` inside a transaction means "outside my
            # transaction": run the command once the caller commits, in its
            # own unit of work, so a conflict there never re-runs the caller.
            outer_uow = _uow_stack.top
            if asynchronous and outer_uow is not None:
                self._defer(
                    outer_uow,
                    command_with_metadata,
                    handler_class,
                    idempotency_key,
                    resolved_priority,
                )
                return None

            return self._run_handler(
                command_with_metadata,
                handler_class,
                span,
                idempotency_key,
                resolved_priority,
                process_start,
            )

    def _leave_to_engine(
        self, command: Command, idempotency_key: str | None, process_start: float
    ) -> int | None:
        """Store an enriched command for the engine and return its stream position.

        Also gives the command an outbox row when the engine reads the command's
        stream category from the broker.

        Raises:
            ValidationError: If the command's ``sequential_by`` value cannot name
                a partition. Nothing is stored.
        """
        domain = self._domain
        needs_outbox_row = self._needs_outbox_row(command)
        if needs_outbox_row:
            # The commit reads the key again for the row. An invalid key is
            # refused here, while the event store does not hold the command yet.
            UnitOfWork._extract_partition_key(
                command,
                domain._partition_keys,
                backfill_suffix_from_config(domain.config),
            )

        position = domain._require_event_store().append(command)

        if needs_outbox_row:
            self._queue_outbox_row(command, idempotency_key, position)
        else:
            _record_async_idempotency(
                domain.idempotency_store, idempotency_key, position
            )

        self._record_metrics(command.__class__.__type__, "enqueued", process_start)

        return position

    def _needs_outbox_row(self, command: Command) -> bool:
        """Return whether the engine gets ``command`` from the broker, through the outbox."""
        domain_meta = command._metadata.domain
        if domain_meta is None or not domain_meta.asynchronous:
            return False
        if not self._domain.has_outbox:
            return False

        return self._reads_from_broker(command)

    def _reads_from_broker(self, command: Command) -> bool:
        """Return whether the engine reads ``command`` through a stream subscription."""
        # A module-level import is circular: the server package imports the domain.
        from protean.server.subscription.profiles import (  # noqa: PLC0415
            SubscriptionType,
        )

        subscription = self._subscription_for(command)
        return subscription.subscription_type == SubscriptionType.STREAM

    def _subscription_for(self, command: Command) -> PlannedSubscription:
        """Return the subscription the engine reads ``command`` through."""
        # A module-level import is circular: the server package imports the domain.
        from protean.server.subscription.planned import (  # noqa: PLC0415
            command_subscription,
        )

        category = derive_command_stream_category(command.meta_.part_of)
        if category not in self._subscriptions:
            self._subscriptions[category] = command_subscription(self._domain, category)
        return self._subscriptions[category]

    def _assert_reaches_handler(self, command: Command) -> None:
        """Refuse an asynchronous command that no outbox would publish.

        Raises:
            ConfigurationError: The engine reads the command from the broker, and
                the outbox is off.
        """
        if not self._domain.has_outbox and self._reads_from_broker(command):
            refuse_async_command_without_outbox(
                command.__class__.__name__,
                derive_command_stream_category(command.meta_.part_of),
                self._subscription_for(command),
                handled_here=self.handler_for(command) is not None,
            )

    def _queue_outbox_row(
        self, command: Command, idempotency_key: str | None, position: int | None
    ) -> None:
        """Save the outbox row of ``command`` with the active unit of work, or at once.

        The idempotency key is recorded as ``accepted`` only once the row is
        saved. A repeat of the key then submits a lost command again.

        Raises:
            TransactionError: If no unit of work is active and the row cannot be
                saved. The event store then holds a command that the engine
                never gets.
        """
        store = self._domain.idempotency_store
        key = idempotency_key if store.is_active else None

        def accept_key() -> None:
            if key:
                store.record_accepted(key, position)

        outer_uow = _uow_stack.top
        if outer_uow is None:
            self._save_outbox_row(command)
            accept_key()
            return

        if key:
            outer_uow._pending_idempotency_results[key] = position

        if outer_uow._started_in is self._domain:
            outer_uow._queued_commands.append(command)

            def accept_key_of_saved_row() -> None:
                if command._metadata.headers.id not in outer_uow._lost_command_ids:
                    accept_key()

            run_after_commit(accept_key_of_saved_row)
            return

        # A unit of work of another domain writes to that domain's databases, so
        # this domain saves the row on its own once that one has committed. The
        # caller's work then stands, so a failure here is logged.
        def save_row_and_accept_key() -> None:
            try:
                self._save_outbox_row(command)
            except Exception:
                logger.exception(
                    "uow.queued_commands_lost",
                    extra={"command_ids": [command._metadata.headers.id]},
                )
            else:
                accept_key()

        run_after_commit(save_row_and_accept_key)

    def _save_outbox_row(self, command: Command) -> None:
        with self._own_context(), UnitOfWork() as uow:
            uow._queued_commands.append(command)

    def _own_context(self) -> AbstractContextManager[Any]:
        """Return a context manager whose block runs under this domain's context."""
        # The end of a context runs the application's teardown functions, so a
        # context of this domain that is already active stays in use.
        active = _domain_context_stack.top
        if active is not None and active.domain is self._domain:
            return nullcontext()
        return self._domain.domain_context()

    def _handles_in_process(self, asynchronous: bool) -> bool:
        """Return whether this process handles the command.

        This process handles it now or after the caller commits. In a sync
        domain, ``process`` still leaves a command with no registered handler to
        the engine.
        """
        return (
            not asynchronous
            or self._domain.config["command_processing"] == Processing.SYNC.value
        )

    def _record_metrics(
        self, command_type: str, status: str, process_start: float
    ) -> None:
        metrics = get_domain_metrics(self._domain)
        attrs = {"command_type": command_type, "status": status}
        metrics.command_processed.add(1, attrs)
        metrics.command_duration.record(time.monotonic() - process_start, attrs)

    def _defer(
        self,
        uow: UnitOfWork,
        command: Command,
        handler_class: type[CommandHandler],
        idempotency_key: str | None,
        priority: int,
    ) -> None:
        """Handle ``command`` once ``uow`` has committed."""

        def run() -> None:
            # ``uow`` can belong to another domain, whose context is then active.
            with self._own_context():
                self._run_deferred(command, handler_class, idempotency_key, priority)

        uow._deferred_commands.append(run)
        # A repeat of the key in this transaction finds it here and returns None
        # instead of deferring a second copy. The outcome reaches the store when
        # the command runs.
        if idempotency_key and self._domain.idempotency_store.is_active:
            uow._pending_idempotency_results[idempotency_key] = None
        # No metric yet: the run records one, "ok" or "error", or counts the
        # command as expired. A run whose idempotency key is already recorded
        # as success or accepted returns early and records no metric.

    def _run_deferred(
        self,
        command: Command,
        handler_class: type[CommandHandler],
        idempotency_key: str | None,
        priority: int,
    ) -> None:
        """Handle a command deferred to the commit of its unit of work.

        Does not run the handler when ``idempotency_key`` is already recorded
        as success or accepted.

        Raises:
            CommandExpiredError: If the command's deadline passed before it ran.
                The handler does not run.
        """
        process_start = time.monotonic()
        command_type = command.__class__.__type__
        headers = command._metadata.headers
        store = self._domain.idempotency_store

        # A sync event handler of the same commit runs before this command and
        # outside the caller's unit of work, so it can run the same key first.
        # Another process can also store the same key for a worker first.
        if (
            idempotency_key
            and store.is_active
            and _is_submitted(store.check(idempotency_key))
        ):
            return

        with self._domain.tracer.start_as_current_span(
            "protean.command.process",
            context=extract_context_from_traceparent(
                headers.traceparent if headers else None
            ),
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            span.set_attribute("protean.command.type", command_type)
            try:
                raise_if_expired(
                    headers, command_type, get_domain_metrics(self._domain)
                )
            except CommandExpiredError as exc:
                set_span_error(span, exc)
                # An error record, not a success, so a repeat call runs again.
                if idempotency_key and store.is_active:
                    store.record_error(idempotency_key, "command_expired")
                raise

            self._run_handler(
                command, handler_class, span, idempotency_key, priority, process_start
            )

    def _run_handler(
        self,
        command: Command,
        handler_class: type[CommandHandler],
        span: Any,
        idempotency_key: str | None,
        priority: int,
        process_start: float,
    ) -> Any:
        """Run ``handler_class`` on an enriched command and return its result.

        Records the outcome on the span, the metrics, the trace emitter and,
        when ``idempotency_key`` is given, the idempotency store.
        """
        domain = self._domain
        store = domain.idempotency_store
        command_type = command.__class__.__type__
        cmd_meta = command._metadata

        message_id = cmd_meta.headers.id if cmd_meta.headers else "unknown"
        message_type = cmd_meta.headers.type if cmd_meta.headers else "unknown"
        stream = getattr(command.meta_.part_of.meta_, "stream_category", "unknown")
        handler_name = handler_class.__name__

        emitter = domain.trace_emitter

        emitter.emit(
            event="handler.started",
            stream=stream,
            message_id=message_id,
            message_type=message_type,
            handler=handler_name,
            worker_id="api",
        )

        start_time = time.monotonic()
        # A subscriber can process several commands under one broker message.
        # The ``finally`` block restores that message, so the commands after
        # this one keep its correlation chain.
        _prev_context = g.get("message_in_context")
        try:
            # Events raised while the handler runs take their trace IDs from it.
            g.message_in_context = Message.from_domain_object(command)

            # ``UnitOfWork.commit()`` reads the priority for the outbox records.
            with processing_priority(priority):
                result = handler_class._handle(command)
        except Exception as exc:
            duration_ms = (time.monotonic() - start_time) * 1000

            set_span_error(span, exc)

            self._record_metrics(command_type, "error", process_start)

            emitter.emit(
                event="handler.failed",
                stream=stream,
                message_id=message_id,
                message_type=message_type,
                status="error",
                handler=handler_name,
                duration_ms=round(duration_ms, 2),
                error=str(exc),
                worker_id="api",
            )

            # A validation error at the command boundary can signal abuse. The
            # ``protean.security`` logger lets operators alert on it apart from
            # the access log.
            if isinstance(exc, ValidationError):
                self._emit_validation_failed(exc, command_type, handler_name)

            # The error record has a short TTL, so a retry can run.
            if idempotency_key and store.is_active:
                store.record_error(idempotency_key, "handler_failed")
            raise
        finally:
            if _prev_context is not None:
                g.message_in_context = _prev_context
            else:
                g.pop("message_in_context", None)

        duration_ms = (time.monotonic() - start_time) * 1000

        self._record_metrics(command_type, "ok", process_start)

        emitter.emit(
            event="handler.completed",
            stream=stream,
            message_id=message_id,
            message_type=message_type,
            handler=handler_name,
            duration_ms=round(duration_ms, 2),
            worker_id="api",
        )

        if idempotency_key and store.is_active:
            _record_after_commit(store.record_success, idempotency_key, result)
        return result

    def handler_for(self, command: Any) -> type[CommandHandler] | None:
        """Return the handler class registered for ``command``, or ``None``."""
        return self._domain._router.command_handler_for(command)

    @staticmethod
    def _emit_validation_failed(
        exc: ValidationError, command_type: str, handler_name: str
    ) -> None:
        """Log a ``ValidationError`` from a handler to ``protean.security``.

        ``InvalidOperationError`` and ``InvalidStateError`` log themselves
        through :func:`protean.exceptions._emit_security_event` when raised in a
        handler.
        """
        log_security_event(
            SECURITY_EVENT_VALIDATION_FAILED,
            command_type=command_type,
            handler=handler_name,
            error=str(exc)[:256],
        )
