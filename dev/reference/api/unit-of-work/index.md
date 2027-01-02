# UnitOfWork

Transaction boundary for persistence operations. Used as a context manager to group multiple repository operations into a single atomic transaction.

See [Unit of Work guide](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/index.md) for practical usage.

Transaction boundary for persistence operations.

One UnitOfWork is one database transaction (ADR-0027). Use it as a context manager. The changes made inside the block commit together when the block ends, and roll back together when it raises::

```
with UnitOfWork():
    repo = domain.repository_for(Order)
    order = repo.get(order_id)
    order.confirm()
    repo.add(order)
```

Command handlers and the `@use_case` decorator run inside a UnitOfWork of their own, so an explicit one usually appears only in application services and scripts.

A UnitOfWork started while another of the same domain is active on the same context joins the outermost one. Every write, read and event goes to the outermost UnitOfWork, and only that one commits or rolls back. A rollback in a nested UnitOfWork rolls back the whole transaction. There are no savepoints. An inner UnitOfWork cannot commit on its own. A commit of the outermost UnitOfWork then rolls back and raises. It raises the exception that failed the nested UnitOfWork, or `TransactionError` when the nested one called `rollback()` without an exception. To coordinate several aggregates, use domain events. Events reach the outbox in the same commit. The outbox delivers them only after the transaction commits (ADR-0015).

Within one transaction, a second read of an aggregate returns the instance already loaded. On commit, the events raised on aggregates saved through `add()` are written to the outbox and dispatched to brokers and the event store. Events raised on an aggregate that was only read are not persisted. The commit also writes an outbox row for each command submitted inside the block that the server reads from the broker. A rollback drops these rows.

In a domain with `command_processing = "sync"`, `domain.process(command, asynchronous=True)` inside the block stores the command at once. The command is handled after the block commits, in its own UnitOfWork. A `sql` event store that shares the `default` database stores it at the commit instead. A rollback then discards it. The deferred commands run in the order they were processed, after the sync event handlers of this commit. When this UnitOfWork commits inside a sync event handler, its events wait for the dispatch already running. Its deferred commands then run before the handlers of those events. A command that a sync event handler defers belongs to the handler's own UnitOfWork. It runs before the deferred commands of the UnitOfWork that raised the event. A rollback means they never run.

`commit()` and `rollback()` run under the domain context the UnitOfWork started in, and raise `TransactionError` under another domain's context.

A UnitOfWork holds the work of one domain. While it is active, starting a UnitOfWork under another domain's context raises `TransactionError`, and so does a read or write through another domain's repository.

Source code in `src/protean/core/unit_of_work.py`

```
def __init__(self) -> None:
    self.domain = current_domain
    self._in_progress = False

    self._sessions: dict[str, SessionProtocol] = {}
    self._messages_to_dispatch: list[tuple[str, dict[str, Any], str | None]] = []
    # One instance per aggregate for the whole transaction, keyed by
    # provider and then by aggregate class and id. A read of an aggregate
    # already here returns this instance, so its versions and event
    # position never have to be reconciled across copies.
    self._identity_map: defaultdict[str, dict[tuple[type, Any], Any]] = defaultdict(
        dict
    )
    # The identity-map entries that were saved, by provider, class and id.
    self._saved: set[tuple[str, type, Any]] = set()
    # Each aggregate that a save wrote, and each one already held that a native
    # claim took, by provider, in the order of the writes. Of the ones listed
    # since it started, a refused native claim restores those that the Unit of
    # Work already held at the start.
    self._written_aggregates: defaultdict[str, list[Aggregate]] = defaultdict(list)
    # The entity classes written through a DAO in this transaction, by
    # provider. A read opens the same session as a write, so the sessions
    # alone do not show whether the transaction changed a database.
    self._written: defaultdict[str, set[type]] = defaultdict(set)
    # Identifies the transaction in progress. A UnitOfWork can be started
    # again after it ends, so the object alone does not.
    self._transaction: object | None = None
    # The domain active when the transaction started. ``domain`` follows
    # the domain context, so it cannot tell which domain's databases this
    # transaction writes to once another domain's context is pushed.
    self._started_in: Domain | None = None

    # ``_nested`` marks a UnitOfWork started while another of the same domain
    # is active on this context. Such a UnitOfWork joins the outer
    # transaction (see ``start``). A nested rollback sets ``_rollback_only`` on the outermost
    # UnitOfWork, and the whole transaction then rolls back.
    # ``_rollback_cause`` keeps the first exception that failed a nested
    # UnitOfWork. The outermost commit raises it for the caller.
    self._nested = False
    self._rollback_only = False
    self._rollback_cause: BaseException | None = None

    # Work that must happen only once this transaction commits (see
    # ``run_after_commit``). A rollback discards it.
    self._after_commit: list[Callable[[], None]] = []

    # Work that must happen only once this transaction has committed and
    # sent every message it queued. A failed send skips it, and a rollback
    # discards it.
    self._after_publish: list[Callable[[], None]] = []

    # Writes that must join this transaction at commit, after the
    # aggregate events go to the event store and before the outbox rows
    # are saved.
    # A shared SQL event store registers one here to insert the messages it
    # held. A rollback discards them.
    self._before_commit: list[Callable[[], None]] = []

    # Commands processed with ``asynchronous=True`` inside this transaction
    # in a sync domain. Each runs once this transaction has committed, in
    # its own UnitOfWork. A rollback discards them.
    self._deferred_commands: list[Callable[[], None]] = []

    # Commands processed inside this transaction that the engine reads from
    # the broker. The commit saves an outbox row for each. A rollback
    # discards them.
    self._queued_commands: list[Command] = []

    # The provider whose outbox gets each queued command's row, by command
    # id.
    self._queued_command_providers: dict[str, str] = {}

    # The providers whose session this commit has committed. One database can
    # commit before another fails, and its rows are then not saved again.
    self._committed_providers: set[str] = set()

    # The ids of the commands whose rows could not be saved although the
    # commit stands. The after-commit callbacks then leave their idempotency
    # keys unrecorded, so a repeat of the key submits the command again.
    self._lost_command_ids: set[str] = set()

    # Results of commands processed inside this transaction, by idempotency
    # key, with None for a deferred command. Their keys reach the
    # idempotency store only on commit, so a repeat of the same key before
    # then is caught here instead.
    self._pending_idempotency_results: dict[str, Any] = {}

    # ``(schema, identifier)`` of each row written by ``save_if_absent``
    # that the latest commit dropped, because another writer committed a
    # row with the same unique key first. Only sessions that stage such
    # rows (in-memory) report drops. Unlike the state above, it outlives
    # the commit, so the caller can read it after the block.
    self._dropped_rows: set[tuple[str, Any]] = set()

    # The entity flags, change trackers and fact events that the saves in
    # this transaction changed. On a provider that undoes the writes, a
    # rollback puts them back, so the same objects can be saved again.
    self._state_undo = _StateUndo()
```

## in_progress

```
in_progress: bool
```

Whether this UnitOfWork has started and not yet committed or rolled back.

## start

```
start() -> None
```

Begin the transaction and push this UnitOfWork onto the context stack.

Opens no session and no database connection. The session, and on SQLAlchemy the `BEGIN`, starts at the first repository access. A handler method that reaches no repository runs no transaction and holds no pooled connection (see ADR-0031).

When another UnitOfWork of the same domain is already active on this context, this one joins it and is not pushed onto the stack. `current_uow` stays the outermost UnitOfWork, and this one's `commit` and `rollback` defer to it.

| RAISES             | DESCRIPTION                                                                         |
| ------------------ | ----------------------------------------------------------------------------------- |
| `TransactionError` | If the active UnitOfWork started in another domain. This UnitOfWork does not start. |

Source code in `src/protean/core/unit_of_work.py`

```
def start(self) -> None:
    """Begin the transaction and push this UnitOfWork onto the context stack.

    Opens no session and no database connection. The session, and on
    SQLAlchemy the ``BEGIN``, starts at the first repository access. A
    handler method that reaches no repository runs no transaction and holds
    no pooled connection (see ADR-0031).

    When another UnitOfWork of the same domain is already active on this
    context, this one joins it and is not pushed onto the stack. ``current_uow`` stays the
    outermost UnitOfWork, and this one's ``commit`` and ``rollback`` defer
    to it.

    Raises:
        TransactionError: If the active UnitOfWork started in another
            domain. This UnitOfWork does not start.
    """
    outermost = _uow_stack.top
    if outermost is not None:
        outermost._reject_work_of(_quiet_find_domain())

    # A UnitOfWork can be reused. Every start sets these flags again.
    # Without the reset, a UnitOfWork used as nested and then reused as the
    # outermost would keep ``_nested=True``. Its commit would then drop the
    # transaction, and the UnitOfWork would stay on the context stack.
    self._nested = outermost is not None
    self._rollback_only = False
    self._rollback_cause = None
    self._dropped_rows = set()
    self._in_progress = True

    if outermost is not None:
        self._started_in = outermost._started_in
        return

    self._transaction = object()
    self._started_in = _quiet_find_domain()

    for provider_name, provider in self.domain.databases.items():
        if DatabaseCapabilities.TRANSACTIONS not in provider.capabilities:
            if DatabaseCapabilities.SIMULATED_TRANSACTIONS in provider.capabilities:
                logger.debug(
                    "Provider '%s' uses simulated transactions. "
                    "Commit and rollback hold only within this process; "
                    "nothing is durable.",
                    provider_name,
                )
            else:
                logger.warning(
                    "Provider '%s' does not support transactions. "
                    "UoW will manage identity map and events "
                    "but commit/rollback are not atomic.",
                    provider_name,
                )

    # Open no session or connection here. ADR-0031 relies on a handler
    # method that reaches no repository holding no pooled connection.
    self._in_progress = True
    _uow_stack.push(self)
```

## commit

```
commit() -> None
```

Commit all changes, persist outbox messages, and dispatch events.

When an event-sourced aggregate's events are appended to a store that commits on its own connection, the stored append is the commit's success. A later failure of the before-commit hooks, the outbox save or the database commit is logged as `uow.commit_failed`, the sessions are rolled back, and the commit continues without raising.

| RAISES                 | DESCRIPTION                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `ExpectedVersionError` | On optimistic concurrency conflict.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `TransactionError`     | If the underlying database commit fails, or if a nested UnitOfWork called rollback() without an exception. The transaction is rolled back first. Also raised before any step when another domain's context is active. Nothing is committed or rolled back, and the UnitOfWork stays in progress. Also raised after the commit, when a synchronously dispatched event handler or a deferred command fails.                                                                                                                                                                                                    |
| `BaseException`        | The exception that failed a nested UnitOfWork, when one did. The transaction is rolled back first.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `IncorrectUsageError`  | An aggregate saved in this transaction is inside an open atomic_change block. Also raised inside a pre invariant that a write to that aggregate runs, and inside a post invariant that assigning one child, changing a child list or ending an atomic_change block runs. Also raised when an event-sourced aggregate's events would be appended to a store that commits on its own connection while another database write ran in this transaction, or beside a state-based aggregate's events. No session is committed, no event of the saved aggregates is appended, and the UnitOfWork stays in progress. |

Source code in `src/protean/core/unit_of_work.py`

```
def commit(self) -> None:
    """Commit all changes, persist outbox messages, and dispatch events.

    When an event-sourced aggregate's events are appended to a store that
    commits on its own connection, the stored append is the commit's
    success. A later failure of the before-commit hooks, the outbox save or
    the database commit is logged as ``uow.commit_failed``, the sessions
    are rolled back, and the commit continues without raising.

    Raises:
        ExpectedVersionError: On optimistic concurrency conflict.
        TransactionError: If the underlying database commit fails, or if a
            nested UnitOfWork called ``rollback()`` without an exception.
            The transaction is rolled back first. Also raised before any
            step when another domain's context is active. Nothing is
            committed or rolled back, and the UnitOfWork stays in
            progress. Also raised after the commit, when a synchronously
            dispatched event handler or a deferred command fails.
        BaseException: The exception that failed a nested UnitOfWork, when
            one did. The transaction is rolled back first.
        IncorrectUsageError: An aggregate saved in this transaction is
            inside an open ``atomic_change`` block. Also raised inside a
            ``pre`` invariant that a write to that aggregate runs, and
            inside a ``post`` invariant that assigning
            one child, changing a child list or ending an
            ``atomic_change`` block runs. Also raised when
            an event-sourced aggregate's events would be appended to a store
            that commits on its own connection while another database write
            ran in this transaction, or beside a state-based aggregate's
            events. No session is committed, no event of the saved
            aggregates is appended, and the UnitOfWork stays in progress.
    """
    logger.debug("uow.committing", extra={"uow_id": id(self)})
    if not self._in_progress:
        raise InvalidOperationError("UnitOfWork is not in progress")

    self._reject_other_domain("commit")

    if self._nested:
        # The outermost UnitOfWork commits for a nested one. A nested
        # UnitOfWork holds no state, and the reset keeps its reuse safe.
        self._reset()
        return

    if self._rollback_only:
        # A nested UnitOfWork rolled back. Nothing is persisted or
        # dispatched. ``rollback()`` clears the cause, so it is read first.
        cause = self._rollback_cause
        self.rollback()
        if cause is not None:
            raise cause
        raise TransactionError(
            "The transaction was marked rollback-only because a nested "
            "UnitOfWork rolled back, so it was rolled back instead of committed."
        )

    self._reject_items_inside_atomic_change()

    events_outside = self._appends_events_outside()
    if events_outside:
        self._reject_writes_beside_appended_events()

    tracer = self.domain.tracer

    with tracer.start_as_current_span(
        "protean.uow.commit",
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        _set_message_ids_on_span(span)
        self._do_commit(span, events_outside)
```

## rollback

```
rollback() -> None
```

Roll back all changes and close sessions.

| RAISES                  | DESCRIPTION                                                                                          |
| ----------------------- | ---------------------------------------------------------------------------------------------------- |
| `InvalidOperationError` | If the UnitOfWork is not in progress.                                                                |
| `TransactionError`      | If another domain's context is active. Nothing is rolled back, and the UnitOfWork stays in progress. |

Source code in `src/protean/core/unit_of_work.py`

```
def rollback(self) -> None:
    """Roll back all changes and close sessions.

    Raises:
        InvalidOperationError: If the UnitOfWork is not in progress.
        TransactionError: If another domain's context is active. Nothing is
            rolled back, and the UnitOfWork stays in progress.
    """
    if not self._in_progress:
        raise InvalidOperationError("UnitOfWork is not in progress")

    self._reject_other_domain("roll back")

    if self._nested:
        # With no savepoints, a nested UnitOfWork cannot roll back only its
        # own work. It marks the outermost UnitOfWork rollback-only instead.
        # The outermost UnitOfWork rolls the sessions back when it exits.
        # Its commit sees the flag, or an exception leaving its block calls
        # its rollback.
        outermost = _uow_stack.top
        if outermost is not None:
            outermost._rollback_only = True
        self._reset()
        return

    # Record UoW outcome for the access log wide event
    from protean.domain.context import has_domain_context  # noqa: PLC0415

    if has_domain_context():
        g._access_log_uow_outcome = "rolled_back"

    # ``_commit_sessions`` pops this UnitOfWork before the relational
    # commit. If that commit fails, the identity check keeps this second
    # pop from removing a parent UnitOfWork.
    if _uow_stack.top is self:
        _uow_stack.pop()

    # The transaction ends here, so drop the participant's exception and the
    # traceback it holds.
    self._rollback_cause = None

    self._advance_kept_versions()
    self._state_undo.restore(self._undoes_writes)

    try:
        for provider_name, session in self._sessions.items():
            self.domain.databases[provider_name]._rollback(session)

        logger.debug("uow.rollback_successful")
    except Exception:
        logger.exception("uow.rollback_failed")

    self._reset()
```

## get_session

```
get_session(provider_name: str, *, domain: Domain | None = None) -> SessionProtocol
```

Return the session for `provider_name`, opening one on first use.

A new session comes from `domain`'s provider, or from the active domain's when `domain` is None.

| RAISES             | DESCRIPTION                                                                                                                                                                                                |
| ------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `TransactionError` | If this UnitOfWork started in a domain other than that one. No session is opened. A UnitOfWork started with no domain context does not raise, and neither does a call with no domain and no active domain. |

Source code in `src/protean/core/unit_of_work.py`

```
def get_session(
    self, provider_name: str, *, domain: "Domain | None" = None
) -> "SessionProtocol":
    """Return the session for ``provider_name``, opening one on first use.

    A new session comes from ``domain``'s provider, or from the active
    domain's when ``domain`` is None.

    Raises:
        TransactionError: If this UnitOfWork started in a domain other than
            that one. No session is opened. A UnitOfWork started with no
            domain context does not raise, and neither does a call with no
            ``domain`` and no active domain.
    """
    # ``current_domain`` is a proxy, and the check compares domains by identity.
    if domain is None or domain is current_domain:
        domain = _quiet_find_domain()
    self._reject_work_of(domain)
    if provider_name in self._sessions:
        return self._sessions[provider_name]
    else:
        return self._initialize_session(provider_name, domain)
```

## register_message

```
register_message(stream: str, message: dict[str, Any], broker_name: str | None = None) -> None
```

Queue `message` for publishing on `stream` after the commit.

The message goes to the `broker_name` broker, or to `default` when `broker_name` is None or names no broker of the domain.

Source code in `src/protean/core/unit_of_work.py`

```
def register_message(
    self, stream: str, message: dict[str, Any], broker_name: str | None = None
) -> None:
    """Queue ``message`` for publishing on ``stream`` after the commit.

    The message goes to the ``broker_name`` broker, or to ``default`` when
    ``broker_name`` is None or names no broker of the domain.
    """
    self._messages_to_dispatch.append((stream, message, broker_name))
```
