# Testing DSL

Test helpers for domains, exported from `protean.testing`. The `given` function is the entry point for most tests: it drives the full command pipeline (command to handler to aggregate to events) and returns a result you assert against.

See the [testing guide](https://docs.proteanhq.com/dev/guides/testing/event-sourcing-tests/index.md) for how these fit together. The [pytest plugin reference](https://docs.proteanhq.com/dev/reference/testing/pytest-plugin/index.md) covers the `--protean-env` and `--update-snapshots` options, the registered markers and the query-shape assertions.

Everything on this page is in `protean.testing.__all__`, except [`DomainFixture`](#domainfixture), which is in `protean.integrations.pytest`. A name in `protean.testing` that this page does not list is internal.

## Entry point

Test helpers for event-sourced aggregates, process managers and projections.

To test an invariant, use `pytest.raises(ValidationError)` directly.

## given

```
given(cls_or_event: type[ProcessManager], *events: Event) -> ProcessManagerResult
```

```
given(cls_or_event: type[Aggregate], *events: Event) -> AggregateResult
```

```
given(cls_or_event: Event, *events: Event) -> EventSequence
```

```
given(cls_or_event: type | Event, *events: Event) -> AggregateResult | ProcessManagerResult | EventSequence
```

Start a test sentence.

- `given(AggregateClass, *events)` returns an `AggregateResult` for event-sourcing tests.
- `given(ProcessManagerClass, *events)` returns a `ProcessManagerResult` for process manager tests.
- `given(event, *events)` returns an `EventSequence` for projection tests, or for process manager tests through `.results_in()`.

Examples::

```
# Event-sourcing test
given(Order)                                    # no history
given(Order, order_created)                     # one event
given(Order, order_created, order_confirmed)    # multiple events

# Process manager test
given(OrderFulfillmentPM, order_placed, payment_confirmed)

# Projection test
given(Registered(user_id="u1", name="Alice"))
given(registered_event, transacted_event)
```

Source code in `src/protean/testing.py`

```
def given(
    cls_or_event: type | Event, *events: Event
) -> AggregateResult | ProcessManagerResult | EventSequence:
    """Start a test sentence.

    - ``given(AggregateClass, *events)`` returns an ``AggregateResult`` for
      event-sourcing tests.
    - ``given(ProcessManagerClass, *events)`` returns a ``ProcessManagerResult``
      for process manager tests.
    - ``given(event, *events)`` returns an ``EventSequence`` for projection tests,
      or for process manager tests through ``.results_in()``.

    Examples::

        # Event-sourcing test
        given(Order)                                    # no history
        given(Order, order_created)                     # one event
        given(Order, order_created, order_confirmed)    # multiple events

        # Process manager test
        given(OrderFulfillmentPM, order_placed, payment_confirmed)

        # Projection test
        given(Registered(user_id="u1", name="Alice"))
        given(registered_event, transacted_event)
    """
    if isinstance(cls_or_event, type):
        if issubclass(cls_or_event, ProcessManager):
            return ProcessManagerResult(cls_or_event, list(events))
        return AggregateResult(cast("type[Aggregate]", cls_or_event), list(events))
    return EventSequence([cls_or_event, *events])
```

## Results

`given(...)` and the helpers below return these result objects. Each carries the events, state and errors produced, so a test asserts against one object instead of inspecting the domain.

Test helpers for event-sourced aggregates, process managers and projections.

To test an invariant, use `pytest.raises(ValidationError)` directly.

## AggregateResult

```
AggregateResult(aggregate_cls: type[Aggregate], given_events: list[Any] | None = None)
```

The result of processing commands against an event-sourced aggregate.

The result forwards attribute access to the aggregate, so `order.status` works on the result. Each `.process()` call runs one more command through the real pipeline::

```
order = (
    given(Order)
    .process(CreateOrder(order_id=oid, customer="Alice", amount=99.99))
    .process(ConfirmOrder(order_id=oid))
    .process(InitiatePayment(order_id=oid, payment_id="pay-001"))
)
```

Create it with `given()`.

Source code in `src/protean/testing.py`

```
def __init__(
    self,
    aggregate_cls: type[Aggregate],
    given_events: list[Any] | None = None,
) -> None:
    self._aggregate_cls = aggregate_cls
    self._given_events = list(given_events or [])
    self._aggregate: Aggregate | None = None
    self._new_events: EventLog = EventLog([])
    self._all_events: list[Any] = []
    self._rejection: Exception | None = None
    self._processed: bool = False
    self._aggregate_id: Any = None
    self._event_count: int = 0
    self._seeded: bool = False
```

### events

```
events: EventLog
```

Events raised by the last command.

### all_events

```
all_events: EventLog
```

Events raised across all `.process()` calls.

### rejection

```
rejection: Exception | None
```

The exception that rejected the last command, or `None`.

### accepted

```
accepted: bool
```

`True` if the last command was processed without exception.

### rejected

```
rejected: bool
```

`True` if the last command raised an exception.

### rejection_messages

```
rejection_messages: list[str]
```

Flat list of error messages from the rejection.

For `ValidationError`, flattens the `messages` dict values. For other exceptions, returns `[str(exc)]`. Returns `[]` if no rejection.

Examples::

```
assert "Order must be confirmed" in result.rejection_messages
```

### aggregate

```
aggregate: Any
```

The aggregate instance, or `None` when none was loaded.

### after

```
after(*events: Any) -> AggregateResult
```

Add more history events, for a BDD "And given" step.

Returns this result for chaining::

```
order = given(Order, order_created)
order = order.after(order_confirmed)
order = order.after(payment_pending)
```

Source code in `src/protean/testing.py`

```
def after(self, *events: Any) -> AggregateResult:
    """Add more history events, for a BDD "And given" step.

    Returns this result for chaining::

        order = given(Order, order_created)
        order = order.after(order_confirmed)
        order = order.after(payment_pending)
    """
    self._given_events.extend(events)
    return self
```

### process

```
process(command: Any, *, correlation_id: str | None = None) -> AggregateResult
```

Dispatch a command through the domain's full processing pipeline.

The first call seeds the event store with the given events. Each call then runs `domain.process(command)` through the real command handler, repository and unit of work. Calls chain::

```
result = (
    given(Order)
    .process(CreateOrder(...))
    .process(ConfirmOrder(...))
)
```

After each call, `.events` holds the events from the last command only. `.all_events` holds the events from all commands. `.accepted` and `.rejected` describe the last command.

Returns this result for chaining.

Source code in `src/protean/testing.py`

```
def process(
    self, command: Any, *, correlation_id: str | None = None
) -> AggregateResult:
    """Dispatch a command through the domain's full processing pipeline.

    The first call seeds the event store with the given events. Each call
    then runs ``domain.process(command)`` through the real command handler,
    repository and unit of work. Calls chain::

        result = (
            given(Order)
            .process(CreateOrder(...))
            .process(ConfirmOrder(...))
        )

    After each call, ``.events`` holds the events from the last command only.
    ``.all_events`` holds the events from all commands. ``.accepted`` and
    ``.rejected`` describe the last command.

    Returns this result for chaining.
    """
    domain = current_domain
    store = _event_store_of(domain)
    self._processed = True
    self._rejection = None

    if self._given_events and not self._seeded:
        self._aggregate_id = self._seed_events(domain)
        self._event_count = len(self._given_events)
        self._seeded = True

    try:
        result = domain.process(
            command, asynchronous=False, correlation_id=correlation_id
        )
    except Exception as exc:  # noqa: BLE001 - recorded as the rejection for the test to assert
        self._rejection = exc
        # Reload the aggregate so it shows the state before the failed
        # command.
        if self._aggregate_id is not None:
            self._aggregate = store.load_aggregate(
                self._aggregate_cls, str(self._aggregate_id)
            )
        self._new_events = EventLog([])
        return self

    # A create command returns the new aggregate's identifier.
    if self._aggregate_id is None:
        self._aggregate_id = result

    aggregate_id_str = str(self._aggregate_id)

    self._aggregate = store.load_aggregate(self._aggregate_cls, aggregate_id_str)

    stream = f"{self._aggregate_cls.meta_.stream_category}-{aggregate_id_str}"
    all_messages = list(store.read_all(stream))
    new_events = [m.to_domain_object() for m in all_messages[self._event_count :]]
    self._new_events = EventLog(new_events)
    self._all_events.extend(new_events)
    self._event_count = len(all_messages)

    return self
```

### \_seed_events

```
_seed_events(domain: Domain) -> Any
```

Write the given events to the event store and run their handlers.

The aggregate is rebuilt from the events to find its identity. The function then adds full metadata to each event and appends it to the event store. `domain.process()` can then load the aggregate through its repository. Under synchronous event processing, the projectors and event handlers run for each seeded event, as a unit of work commit runs them. Projections and other side effects are then in place when the command under test runs.

| RETURNS | DESCRIPTION               |
| ------- | ------------------------- |
| `Any`   | The aggregate identifier. |

Source code in `src/protean/testing.py`

```
def _seed_events(self, domain: Domain) -> Any:
    """Write the given events to the event store and run their handlers.

    The aggregate is rebuilt from the events to find its identity. The
    function then adds full metadata to each event and appends it to the event
    store. ``domain.process()`` can then load the aggregate through its
    repository.
    Under synchronous event processing, the projectors and event handlers run
    for each seeded event, as a unit of work commit runs them. Projections
    and other side effects are then in place when the command under test
    runs.

    Returns:
        The aggregate identifier.
    """
    event_store = _event_store_of(domain)

    temp_aggregate = self._aggregate_cls.from_events(self._given_events)
    id_field_name = getattr(self._aggregate_cls, _ID_FIELD_NAME)
    aggregate_id = getattr(temp_aggregate, id_field_name)

    stream_category = self._aggregate_cls.meta_.stream_category
    stream = f"{stream_category}-{aggregate_id}"

    enriched_events = []
    for i, event in enumerate(self._given_events):
        version = i + 1
        event_identity = f"{stream}-{version}"

        headers = MessageHeaders(
            id=event_identity,
            type=event.__class__.__type__,
            stream=stream,
            time=event._metadata.headers.time
            if (event._metadata.headers and event._metadata.headers.time)
            else None,
        )

        envelope = MessageEnvelope.build(event.payload)

        domain_meta = DomainMeta(
            kind="EVENT",
            fqn=fqn(event.__class__),
            stream_category=stream_category,
            version=event.__class__.__version__,
            sequence_id=str(version),
            asynchronous=False,
        )

        metadata = Metadata(
            headers=headers,
            envelope=envelope,
            domain=domain_meta,
        )

        enriched = event.__class__._rebuild_from_values(
            **event._live_values(),
            _expected_version=i - 1,
            _metadata=metadata,
        )

        event_store.append(enriched)
        enriched_events.append(enriched)

    # ``dispatch_events_sync`` handles events breadth-first. When a seeded
    # event starts a multi-step process manager, ``dispatch_events_sync`` runs
    # every step of it (ADR-0053).
    if domain.config["event_processing"] == Processing.SYNC.value:
        dispatch_events_sync(enriched_events, domain.handlers_for)

    return aggregate_id
```

## ProcessResult

```
ProcessResult(*, result: Any, events: list[Any], error: Exception | None)
```

The outcome of process_and_wait.

Create it with process_and_wait.

Example::

```
outcome = process_and_wait(PlaceOrder(order_id="o1", ...), domain)

assert outcome.succeeded
assert OrderPlaced in outcome.events
assert outcome.events[OrderPlaced].order_id == "o1"
```

Source code in `src/protean/testing.py`

```
def __init__(
    self,
    *,
    result: Any,
    events: list[Any],
    error: Exception | None,
) -> None:
    self._result = result
    self._events = EventLog(events)
    self._error = error
```

### result

```
result: Any
```

The command handler's return value, or the enqueued command's position.

Synchronous processing gives the return value. Asynchronous processing gives the store position of the enqueued command.

### events

```
events: EventLog
```

Every event raised in the command's correlation chain, in time order.

### error

```
error: Exception | None
```

The exception raised by Domain.process, or `None`.

It covers a synchronous handler error and any submission-time rejection in either mode: an unregistered command, an expired deadline, a duplicate key, or an enrichment `ValidationError`. An asynchronous handler fails after the command is enqueued. The engine absorbs that failure through retries and the DLQ, and it does not appear here.

### succeeded

```
succeeded: bool
```

`True` if Domain.process raised no exception.

In asynchronous mode it reports whether the submission succeeded. The engine absorbs handler failures, so they never make it `False`.

### failed

```
failed: bool
```

`True` if Domain.process raised an exception.

It is the opposite of succeeded, so in asynchronous mode it also reports only on the submission.

## ProcessManagerResult

```
ProcessManagerResult(pm_cls: type[ProcessManager], events: list[Any] | None = None, *, correlation_value: str | None = None)
```

The result of feeding events through a process manager.

The result forwards attribute access to the process manager instance, so `result.status` works on the result. Create it with `given(PMClass, *events)` or `given(*events).results_in(PMClass)`.

Example::

```
result = given(
    OrderFulfillmentPM,
    OrderPlaced(order_id="o1", customer_id="c1", total=100.0),
    PaymentConfirmed(payment_id="p1", order_id="o1", amount=100.0),
)
assert result.status == "awaiting_shipment"
assert not result.is_complete
assert result.transition_count == 2
```

Source code in `src/protean/testing.py`

```
def __init__(
    self,
    pm_cls: type[ProcessManager],
    events: list[Any] | None = None,
    *,
    correlation_value: str | None = None,
) -> None:
    self._pm_cls = pm_cls
    self._events = list(events or [])
    self._pm_instance: ProcessManager | None = None
    self._transition_count: int = 0
    self._correlation_value = correlation_value
    self._processed: bool = False

    if self._events:
        self._process_events()
```

### is_complete

```
is_complete: bool
```

`True` if the process manager has been marked as complete.

### not_started

```
not_started: bool
```

`True` if no instance was found because no start event matched.

### transition_count

```
transition_count: int
```

Number of transitions (handler invocations) recorded.

### process_manager

```
process_manager: Any
```

The process manager instance, or `None` if not found.

### \_process_events

```
_process_events() -> None
```

Feed all events through the process manager, breadth-first.

`dispatch_events_sync` handles events breadth-first, so a multi-step process manager runs to completion under synchronous processing (ADR-0053).

Source code in `src/protean/testing.py`

```
def _process_events(self) -> None:
    """Feed all events through the process manager, breadth-first.

    ``dispatch_events_sync`` handles events breadth-first, so a multi-step
    process manager runs to completion under synchronous processing
    (ADR-0053).
    """
    dispatch_events_sync(self._events, lambda _event: [self._pm_cls])
    self._processed = True
    self._load_pm()
```

### \_load_pm

```
_load_pm() -> None
```

Load the PM instance from the event store after processing.

Source code in `src/protean/testing.py`

```
def _load_pm(self) -> None:
    """Load the PM instance from the event store after processing."""
    correlation_value = self._correlation_value
    if correlation_value is None:
        correlation_value = self._infer_correlation_value()

    if correlation_value is None:
        self._pm_instance = None
        self._transition_count = 0
        return

    stream_name = f"{self._pm_cls.meta_.stream_category}-{correlation_value}"
    messages = list(_event_store_of(current_domain).read_all(stream_name))

    if messages:
        self._pm_instance = self._pm_cls._from_transitions(
            messages, correlation_value
        )
        self._transition_count = len(messages)
    else:
        self._pm_instance = None
        self._transition_count = 0
```

### \_infer_correlation_value

```
_infer_correlation_value() -> str | None
```

Infer the correlation value from the first event and the PM's handlers.

Source code in `src/protean/testing.py`

```
def _infer_correlation_value(self) -> str | None:
    """Infer the correlation value from the first event and the PM's handlers."""
    if not self._events:
        return None

    first_event = self._events[0]
    handlers = self._pm_cls._handlers.get(
        first_event.__class__.__type__
    ) or self._pm_cls._handlers.get("$any")

    if not handlers:
        return None

    handler_method = next(iter(handlers))
    correlate_spec = getattr(handler_method, "_correlate", None)
    if correlate_spec is None:
        return None

    return _resolve_correlation_value(first_event, correlate_spec)
```

## ProjectionResult

```
ProjectionResult(projection_cls: type, projection: Any)
```

The result of querying a projection after processing events.

The result forwards attribute access to the projection record.

Example::

```
result = given(registered_event).then(Balances, id="u1")

assert result.found
result.has(name="Alice", balance=0)
assert result.projection.name == "Alice"
```

Source code in `src/protean/testing.py`

```
def __init__(self, projection_cls: type, projection: Any) -> None:
    self._projection_cls = projection_cls
    self._projection = projection
```

### found

```
found: bool
```

`True` if the projection record was found.

### not_found

```
not_found: bool
```

`True` if the projection record was not found.

### projection

```
projection: Any
```

The projection instance, or `None` if not found.

### has

```
has(**expected: Any) -> ProjectionResult
```

Assert that the projection has the expected attribute values.

Returns this result for chaining.

| RAISES           | DESCRIPTION                      |
| ---------------- | -------------------------------- |
| `AssertionError` | If any attribute does not match. |

Example::

```
result.has(name="Alice", balance=100)
```

Source code in `src/protean/testing.py`

```
def has(self, **expected: Any) -> ProjectionResult:
    """Assert that the projection has the expected attribute values.

    Returns this result for chaining.

    Raises:
        AssertionError: If any attribute does not match.

    Example::

        result.has(name="Alice", balance=100)
    """
    if self._projection is None:
        raise AssertionError(
            f"{self._projection_cls.__name__} projection not found"
        )
    for attr, expected_value in expected.items():
        try:
            actual = getattr(self._projection, attr)
        except AttributeError:
            raise AssertionError(
                f"{self._projection_cls.__name__} has no attribute '{attr}'"
            ) from None
        if actual != expected_value:
            raise AssertionError(
                f"{self._projection_cls.__name__}.{attr}: "
                f"expected {expected_value!r}, got {actual!r}"
            )
    return self
```

## EventLog

```
EventLog(events: list[Any])
```

An ordered collection of domain events that a test queries by event class.

`event_cls in log` is true when an event of that class is present. `log[event_cls]` returns the first event of that class and raises `KeyError` when there is none. `log[index]` returns the event at that position.

Examples::

```
assert PaymentPending in log
assert log[PaymentPending].payment_id == "pay-001"
assert log.get(PaymentFailed) is None
assert log.types == [PaymentPending]
assert len(log) == 1
assert log.first is placed_event
assert log                          # truthy when non-empty
```

Source code in `src/protean/testing.py`

```
def __init__(self, events: list[Any]) -> None:
    self._events = list(events)
```

### types

```
types: list[type]
```

Event classes, in event order.

### first

```
first: Any | None
```

First event, or `None` if empty.

### last

```
last: Any | None
```

Last event, or `None` if empty.

### get

```
get(event_cls: type, default: Any = None) -> Any
```

Return the first event of `event_cls`, or `default` when there is none.

Source code in `src/protean/testing.py`

```
def get(self, event_cls: type, default: Any = None) -> Any:
    """Return the first event of ``event_cls``, or ``default`` when there is none."""
    for e in self._events:
        if isinstance(e, event_cls):
            return e
    return default
```

### of_type

```
of_type(event_cls: type) -> list[Any]
```

Return all events of the given type.

Source code in `src/protean/testing.py`

```
def of_type(self, event_cls: type) -> list[Any]:
    """Return all events of the given type."""
    return [e for e in self._events if isinstance(e, event_cls)]
```

## EventSequence

```
EventSequence(events: list[Any])
```

A sequence of domain events for testing projections.

`given()` returns it when every argument is an event instance.

Example::

```
result = given(
    Registered(user_id="u1", name="Alice"),
    Transacted(user_id="u1", amount=100),
).then(Balances, id="u1")

result.has(name="Alice", balance=100)
```

Source code in `src/protean/testing.py`

```
def __init__(self, events: list[Any]) -> None:
    self._events = list(events)
```

### then

```
then(projection_cls: type, **identity: Any) -> ProjectionResult
```

Run the events through their handlers and load the projection record.

Each event goes to its registered projectors and event handlers, breadth-first (ADR-0053).

| PARAMETER        | DESCRIPTION                                                                                                                                        |
| ---------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| `projection_cls` | The projection class to query. **TYPE:** `type`                                                                                                    |
| `**identity`     | A keyword naming the projection's identifier field, such as id="u1". The first value is used to load the record. **TYPE:** `Any` **DEFAULT:** `{}` |

| RETURNS            | DESCRIPTION                                                      |
| ------------------ | ---------------------------------------------------------------- |
| `ProjectionResult` | A result whose found is False when no record has the identifier. |

| RAISES       | DESCRIPTION                      |
| ------------ | -------------------------------- |
| `ValueError` | If no identity keyword is given. |

Source code in `src/protean/testing.py`

```
def then(self, projection_cls: type, **identity: Any) -> ProjectionResult:
    """Run the events through their handlers and load the projection record.

    Each event goes to its registered projectors and event handlers,
    breadth-first (ADR-0053).

    Args:
        projection_cls: The projection class to query.
        **identity: A keyword naming the projection's identifier field,
            such as ``id="u1"``. The first value is used to load the
            record.

    Returns:
        A result whose ``found`` is False when no record has the identifier.

    Raises:
        ValueError: If no identity keyword is given.
    """
    if not identity:
        raise ValueError(
            "then() requires at least one keyword argument to identify "
            "the projection record (e.g., id='u1')"
        )

    domain = current_domain

    dispatch_events_sync(self._events, domain.handlers_for)

    repo = domain.repository_for(projection_cls)
    identifier_value = next(iter(identity.values()))

    try:
        projection = repo.get(identifier_value)
    except ObjectNotFoundError:
        projection = None

    return ProjectionResult(projection_cls, projection)
```

### results_in

```
results_in(pm_cls: type, **identity: Any) -> ProcessManagerResult
```

Feed events through a process manager and return the result.

It does the same as `given(PMClass, *events)`, with the events written first::

```
result = given(
    OrderPlaced(order_id="o1", ...),
    PaymentConfirmed(order_id="o1", ...),
).results_in(OrderFulfillmentPM, id="o1")
```

| PARAMETER    | DESCRIPTION                                                                                                                                                                                               |
| ------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `pm_cls`     | The process manager class. **TYPE:** `type`                                                                                                                                                               |
| `**identity` | Keyword that identifies the process manager instance to load. Its first value is the correlation value. When omitted, the correlation value comes from the first event. **TYPE:** `Any` **DEFAULT:** `{}` |

Source code in `src/protean/testing.py`

```
def results_in(self, pm_cls: type, **identity: Any) -> ProcessManagerResult:
    """Feed events through a process manager and return the result.

    It does the same as ``given(PMClass, *events)``, with the events written
    first::

        result = given(
            OrderPlaced(order_id="o1", ...),
            PaymentConfirmed(order_id="o1", ...),
        ).results_in(OrderFulfillmentPM, id="o1")

    Args:
        pm_cls: The process manager class.
        **identity: Keyword that identifies the process manager instance to
            load. Its first value is the correlation value. When omitted,
            the correlation value comes from the first event.
    """
    identifier_value = next(iter(identity.values()), None) if identity else None
    return ProcessManagerResult(
        cast("type[ProcessManager]", pm_cls),
        self._events,
        correlation_value=identifier_value,
    )
```

## Helpers

`drain` and `process_and_wait` exist because asynchronous processing has no natural join point in a test. They run the engine until it is idle, so a test does not sleep for a guessed duration. Prefer them to a bare `sleep`, which is the single most common cause of a test that passes locally and flakes in CI.

`get_generic_test_dir` is deprecated

`get_generic_test_dir()` is deprecated since 0.19.0 and removed in 0.21.0. Each call raises `RemovedInProtean021Warning`. See [Adapter Conformance Testing](https://docs.proteanhq.com/dev/reference/testing/conformance/#port-suites-under-testsconformance).

Test helpers for event-sourced aggregates, process managers and projections.

To test an invariant, use `pytest.raises(ValidationError)` directly.

## drain

```
drain(domain: Domain | None = None, *, until: Callable[[], bool] | None = None, max_cycles: int = 5) -> int
```

Run the engine in test mode until `until` is truthy or the budget runs out.

Each cycle runs one test-mode engine pass, which processes the outbox, the broker, the subscriptions and their handlers until nothing is left.

| PARAMETER    | DESCRIPTION                                                                                                                           |
| ------------ | ------------------------------------------------------------------------------------------------------------------------------------- |
| `domain`     | The domain to drain. Defaults to current_domain. **TYPE:** \`Domain                                                                   |
| `until`      | Predicate that stops draining once it returns truthy. When omitted, one engine pass runs. **TYPE:** \`Callable\[[], bool\]            |
| `max_cycles` | Upper bound on engine passes, so an until that never holds cannot hang the test. Must be at least 1. **TYPE:** `int` **DEFAULT:** `5` |

| RETURNS | DESCRIPTION                                                    |
| ------- | -------------------------------------------------------------- |
| `int`   | The number of engine passes run. When until is given and never |
| `int`   | becomes truthy, this is max_cycles and the call emits a        |
| `int`   | UserWarning.                                                   |

| RAISES       | DESCRIPTION                   |
| ------------ | ----------------------------- |
| `ValueError` | If max_cycles is less than 1. |

Example::

```
drain(domain, until=lambda: repo.get("o1").status == "shipped")
```

Source code in `src/protean/testing.py`

```
def drain(
    domain: Domain | None = None,
    *,
    until: Callable[[], bool] | None = None,
    max_cycles: int = 5,
) -> int:
    """Run the engine in test mode until ``until`` is truthy or the budget runs out.

    Each cycle runs one test-mode engine pass, which processes the outbox,
    the broker, the subscriptions and their handlers until nothing is left.

    Args:
        domain: The domain to drain. Defaults to ``current_domain``.
        until: Predicate that stops draining once it returns truthy. When
            omitted, one engine pass runs.
        max_cycles: Upper bound on engine passes, so an ``until`` that never
            holds cannot hang the test. Must be at least 1.

    Returns:
        The number of engine passes run. When ``until`` is given and never
        becomes truthy, this is ``max_cycles`` and the call emits a
        ``UserWarning``.

    Raises:
        ValueError: If ``max_cycles`` is less than 1.

    Example::

        drain(domain, until=lambda: repo.get("o1").status == "shipped")
    """
    if max_cycles < 1:
        raise ValueError("max_cycles must be at least 1")

    domain = domain if domain is not None else current_domain

    # The server engine is a large subsystem. Importing it here keeps
    # ``import protean.testing`` fast.
    from protean.server.engine import Engine  # noqa: PLC0415

    for cycle in range(max_cycles):
        Engine(domain=domain, test_mode=True).run()
        if until is None or until():
            return cycle + 1

    # Only an ``until`` that stayed falsy on every pass reaches here, because a
    # ``None`` predicate returns after the first pass.
    warnings.warn(
        f"drain() exhausted max_cycles={max_cycles} before `until` became "
        "truthy; the awaited effect may not have settled. Raise max_cycles "
        "if the flow needs more engine passes.",
        UserWarning,
        stacklevel=2,
    )
    return max_cycles
```

## process_and_wait

```
process_and_wait(command: Any, domain: Domain | None = None, *, until: Callable[[], bool] | None = None, max_cycles: int = 5) -> ProcessResult
```

Process a command and wait for its effects to settle.

The same test body works in both processing modes. With `event_processing` and `command_processing` set to `"sync"`, the whole chain runs inline during the call, and the call returns at once. In asynchronous mode, the default, the command is enqueued. A bounded test-mode engine then drains the outbox, broker and handlers before the call returns.

| PARAMETER    | DESCRIPTION                                                                                                                   |
| ------------ | ----------------------------------------------------------------------------------------------------------------------------- |
| `command`    | The command instance to process. **TYPE:** `Any`                                                                              |
| `domain`     | The domain to process against. Defaults to current_domain. **TYPE:** \`Domain                                                 |
| `until`      | Predicate passed to drain. Only in asynchronous mode, draining stops once it returns truthy. **TYPE:** \`Callable\[[], bool\] |
| `max_cycles` | Upper bound on engine passes when draining (see drain). **TYPE:** `int` **DEFAULT:** `5`                                      |

| RETURNS         | DESCRIPTION                                                              |
| --------------- | ------------------------------------------------------------------------ |
| `ProcessResult` | A ProcessResult with the command                                         |
| `ProcessResult` | result, the events raised, and any synchronous or submission-time error. |

Example::

```
outcome = process_and_wait(PlaceOrder(order_id="o1", ...), domain)
assert outcome.succeeded
assert OrderPlaced in outcome.events
```

Source code in `src/protean/testing.py`

```
def process_and_wait(
    command: Any,
    domain: Domain | None = None,
    *,
    until: Callable[[], bool] | None = None,
    max_cycles: int = 5,
) -> ProcessResult:
    """Process a command and wait for its effects to settle.

    The same test body works in both processing modes. With ``event_processing``
    and ``command_processing`` set to ``"sync"``, the whole chain runs inline
    during the call, and the call returns at once. In asynchronous mode, the
    default, the command is enqueued. A bounded test-mode engine then drains the
    outbox, broker and handlers before the call returns.

    Args:
        command: The command instance to process.
        domain: The domain to process against. Defaults to
            ``current_domain``.
        until: Predicate passed to [`drain`][protean.testing.drain]. Only in
            asynchronous mode, draining stops once it returns truthy.
        max_cycles: Upper bound on engine passes when draining (see
            [`drain`][protean.testing.drain]).

    Returns:
        A [`ProcessResult`][protean.testing.ProcessResult] with the command
        result, the events raised, and any synchronous or submission-time error.

    Example::

        outcome = process_and_wait(PlaceOrder(order_id="o1", ...), domain)
        assert outcome.succeeded
        assert OrderPlaced in outcome.events
    """
    domain = domain if domain is not None else current_domain
    correlation_id = new_correlation_id()

    result: Any = None
    error: Exception | None = None
    try:
        result = domain.process(command, correlation_id=correlation_id)
    except Exception as exc:  # noqa: BLE001 - recorded in the outcome for the test to assert
        error = exc

    # Drain only when something is left to process asynchronously. A
    # synchronous failure already ran and rolled back inline, so the engine has
    # nothing to do.
    needs_drain = error is None and Processing.ASYNC.value in (
        domain.config["command_processing"],
        domain.config["event_processing"],
    )
    if needs_drain:
        drain(domain, until=until, max_cycles=max_cycles)

    events = _events_for_correlation(domain, correlation_id)
    return ProcessResult(result=result, events=events, error=error)
```

## assert_chain

```
assert_chain(chain: Sequence[CausationNode], expected: Sequence[str | type]) -> None
```

Assert that a correlation chain matches an expected message sequence.

Compares the `message_type` of each CausationNode against the expected names, in order.

| PARAMETER  | DESCRIPTION                                                                                                                                                          |
| ---------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `chain`    | Nodes in order, usually from domain.correlation_trace(correlation_id). **TYPE:** `Sequence[CausationNode]`                                                           |
| `expected` | Expected message types. Each one is a string matched against CausationNode.message_type, or a domain element class whose __type__ is used. **TYPE:** \`Sequence\[str |

| RAISES           | DESCRIPTION                                             |
| ---------------- | ------------------------------------------------------- |
| `AssertionError` | If the chain length or any message type does not match. |

Example::

```
from protean.testing import assert_chain

chain = domain.correlation_trace(correlation_id)
assert_chain(chain, [
    "Test.PlaceOrder.v1",
    "Test.OrderPlaced.v1",
    "Test.ConfirmOrder.v1",
    "Test.OrderConfirmed.v1",
])

# Or using classes directly:
assert_chain(chain, [PlaceOrder, OrderPlaced, ConfirmOrder, OrderConfirmed])
```

Source code in `src/protean/testing.py`

```
def assert_chain(
    chain: Sequence[CausationNode],
    expected: Sequence[str | type],
) -> None:
    """Assert that a correlation chain matches an expected message sequence.

    Compares the ``message_type`` of each
    [`CausationNode`][protean.infra.causation.CausationNode] against the expected
    names, in order.

    Args:
        chain: Nodes in order, usually from
            ``domain.correlation_trace(correlation_id)``.
        expected: Expected message types. Each one is a string matched against
            ``CausationNode.message_type``, or a domain element class whose
            ``__type__`` is used.

    Raises:
        AssertionError: If the chain length or any message type does not
            match.

    Example::

        from protean.testing import assert_chain

        chain = domain.correlation_trace(correlation_id)
        assert_chain(chain, [
            "Test.PlaceOrder.v1",
            "Test.OrderPlaced.v1",
            "Test.ConfirmOrder.v1",
            "Test.OrderConfirmed.v1",
        ])

        # Or using classes directly:
        assert_chain(chain, [PlaceOrder, OrderPlaced, ConfirmOrder, OrderConfirmed])
    """
    actual_types = [node.message_type for node in chain]
    expected_types = [getattr(e, "__type__", e) for e in expected]

    if actual_types != expected_types:
        raise AssertionError(
            f"Chain mismatch.\n  Expected: {expected_types}\n  Actual:   {actual_types}"
        )
```

## assert_snapshot

```
assert_snapshot(obj: Any, name: str, *, exclude: list[str] | None = None) -> None
```

Compare `obj` against a stored JSON snapshot.

The first run writes the snapshot file, and so does a run with `--update-snapshots` passed to pytest. Later runs compare the current state with the stored snapshot and show a unified diff on a mismatch. The function stores snapshot files under::

```
<test_file_dir>/__snapshots__/<test_module_name>/<name>.json
```

| PARAMETER | DESCRIPTION                                                                                                  |
| --------- | ------------------------------------------------------------------------------------------------------------ |
| `obj`     | A domain object (with .to_dict()), a plain dict, or a Pydantic model (with .model_dump()). **TYPE:** `Any`   |
| `name`    | Short name for the snapshot, used as the file stem. **TYPE:** `str`                                          |
| `exclude` | Field names to strip before comparison, such as volatile fields like id or created_at. **TYPE:** \`list[str] |

| RAISES           | DESCRIPTION                                                                              |
| ---------------- | ---------------------------------------------------------------------------------------- |
| `AssertionError` | If the current state does not match the stored snapshot.                                 |
| `TypeError`      | If obj cannot be converted to a dict.                                                    |
| `ValueError`     | If name is not a plain file name: it contains a path separator, . or .., or is absolute. |

Examples::

```
from protean.testing import assert_snapshot

order = Order(customer_id="c1", items=[OrderItem(...)])
assert_snapshot(order, "order_with_items")

# Exclude volatile fields
assert_snapshot(order, "order_stable", exclude=["id", "created_at"])

# Works with plain dicts
assert_snapshot(result.to_dict(), "pm_state")

# Regenerate all snapshots:
#   pytest --update-snapshots
```

Source code in `src/protean/testing.py`

```
def assert_snapshot(
    obj: Any,
    name: str,
    *,
    exclude: list[str] | None = None,
) -> None:
    """Compare ``obj`` against a stored JSON snapshot.

    The first run writes the snapshot file, and so does a run with
    ``--update-snapshots`` passed to pytest. Later runs compare the current state
    with the stored snapshot and show a unified diff on a mismatch. The function
    stores snapshot files under::

        <test_file_dir>/__snapshots__/<test_module_name>/<name>.json

    Args:
        obj: A domain object (with ``.to_dict()``), a plain dict, or a
            Pydantic model (with ``.model_dump()``).
        name: Short name for the snapshot, used as the file stem.
        exclude: Field names to strip before comparison, such as volatile fields
            like ``id`` or ``created_at``.

    Raises:
        AssertionError: If the current state does not match the stored
            snapshot.
        TypeError: If ``obj`` cannot be converted to a dict.
        ValueError: If ``name`` is not a plain file name: it contains a path
            separator, ``.`` or ``..``, or is absolute.

    Examples::

        from protean.testing import assert_snapshot

        order = Order(customer_id="c1", items=[OrderItem(...)])
        assert_snapshot(order, "order_with_items")

        # Exclude volatile fields
        assert_snapshot(order, "order_stable", exclude=["id", "created_at"])

        # Works with plain dicts
        assert_snapshot(result.to_dict(), "pm_state")

        # Regenerate all snapshots:
        #   pytest --update-snapshots
    """
    data = _snapshot_data(obj, exclude)

    snapshot_dir = _snapshot_dir_for_caller()

    # A path in the name could write outside the snapshot directory.
    name_path = Path(name)
    if (
        name_path.is_absolute()
        or len(name_path.parts) != 1
        or any(part in (".", "..") for part in name_path.parts)
    ):
        raise ValueError(
            f"Invalid snapshot name {name!r}: "
            "must be a simple file name without path separators"
        )

    snapshot_file = snapshot_dir / f"{name}.json"

    current_json = (
        json.dumps(data, indent=2, sort_keys=True, default=_snapshot_json_default)
        + "\n"
    )

    if _update_snapshots or not snapshot_file.exists():
        snapshot_dir.mkdir(parents=True, exist_ok=True)
        snapshot_file.write_text(current_json, encoding="utf-8")
        return

    stored_json = snapshot_file.read_text(encoding="utf-8")

    if current_json == stored_json:
        return

    diff = difflib.unified_diff(
        stored_json.splitlines(keepends=True),
        current_json.splitlines(keepends=True),
        fromfile=f"stored: {name}.json",
        tofile=f"current: {name}.json",
    )
    diff_text = "".join(diff)
    raise AssertionError(
        f"Snapshot mismatch for '{name}'.\n"
        f"Run pytest --update-snapshots to update.\n\n{diff_text}"
    )
```

## get_generic_test_dir

```
get_generic_test_dir() -> Path
```

Return the path to the database conformance suite.

Any database provider can run these tests to check that it implements the required capabilities. Pass the path to `pytest` or to `protean test test-adapter`.

Deprecated since 0.19.0 and removed in 0.21.0. Each call raises `RemovedInProtean021Warning`. Run `protean test test-adapter --provider <name>` from a source checkout instead.

| RETURNS | DESCRIPTION                                |
| ------- | ------------------------------------------ |
| `Path`  | The tests/conformance/database/ directory. |

| RAISES              | DESCRIPTION                                                                                                                   |
| ------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `FileNotFoundError` | If the suite's directory is not available, for example when Protean is installed from a wheel and not from a source checkout. |

Example::

```
from protean.testing import get_generic_test_dir

# In an external adapter's conftest.py or test runner
suite_dir = get_generic_test_dir()
# Pass to pytest:
# pytest.main([str(suite_dir), "--port", "database", "--adapter", "my_adapter"])
```

Source code in `src/protean/testing.py`

```
def get_generic_test_dir() -> Path:
    """Return the path to the database conformance suite.

    Any database provider can run these tests to check that it implements the
    required capabilities. Pass the path to ``pytest`` or to
    ``protean test test-adapter``.

    Deprecated since 0.19.0 and removed in 0.21.0. Each call raises
    ``RemovedInProtean021Warning``. Run ``protean test test-adapter --provider
    <name>`` from a source checkout instead.

    Returns:
        The ``tests/conformance/database/`` directory.

    Raises:
        FileNotFoundError: If the suite's directory is not available, for
            example when Protean is installed from a wheel and not from a source
            checkout.

    Example::

        from protean.testing import get_generic_test_dir

        # In an external adapter's conftest.py or test runner
        suite_dir = get_generic_test_dir()
        # Pass to pytest:
        # pytest.main([str(suite_dir), "--port", "database", "--adapter", "my_adapter"])
    """
    warn_from_registry("get_generic_test_dir", "protean.testing.get_generic_test_dir()")
    # This file is src/protean/testing.py, so the repo root is three levels up.
    candidate = Path(__file__).resolve().parent.parent.parent / (
        "tests/conformance/database"
    )
    if candidate.is_dir():
        return candidate

    raise FileNotFoundError(
        "The database conformance suite was not found. "
        "This is expected when Protean is installed from a wheel. "
        "To run conformance tests, install Protean from source: "
        "pip install -e 'protean[dev]' or use a source checkout."
    )
```

## DomainFixture

`DomainFixture` sets up a domain for a test suite and clears its data after each test. [Fixtures and Patterns](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/#domainfixture) has the `conftest.py` recipes.

Set up, activate, reset and tear down a Protean domain for tests.

| PARAMETER | DESCRIPTION                               |
| --------- | ----------------------------------------- |
| `domain`  | The domain under test. **TYPE:** `Domain` |

Example, in `conftest.py`::

```
import pytest
from protean.integrations.pytest import DomainFixture

@pytest.fixture(scope="session")
def identity_fixture():
    from identity.domain import identity
    fixture = DomainFixture(identity)
    fixture.setup()
    yield fixture
    fixture.teardown()

@pytest.fixture(autouse=True)
def _ctx(identity_fixture):
    with identity_fixture.domain_context():
        yield
```

Source code in `src/protean/integrations/pytest/testbed.py`

```
def __init__(self, domain: Domain) -> None:
    self.domain = domain
```

## setup

```
setup() -> None
```

Initialize the domain, check its brokers, and create its database schema.

`domain.init()` registers all domain elements. The method then pings every configured broker once and emits a `UserWarning` for each one that does not answer. The warning names the broker and its URI, with any password replaced by `***`. When the broker has no URI, the warning names the broker's provider. The warning also names the provider when the URI cannot be shown without risking part of the password. Last, the method creates database tables for every configured provider.

The method still returns normally after a warning, so tests that never touch the broker keep running. Run pytest with `-W error::UserWarning` to make the warning fatal.

Source code in `src/protean/integrations/pytest/testbed.py`

```
def setup(self) -> None:
    """Initialize the domain, check its brokers, and create its database schema.

    ``domain.init()`` registers all domain elements. The method then pings every
    configured broker once and emits a ``UserWarning`` for each one that does
    not answer. The warning names the broker and its URI, with any password
    replaced by ``***``. When the broker has no URI, the warning names the
    broker's provider. The warning also names the provider when the URI cannot
    be shown without risking part of the password. Last, the method creates
    database tables for every configured provider.

    The method still returns normally after a warning, so tests that never
    touch the broker keep running. Run pytest with ``-W error::UserWarning`` to
    make the warning fatal.
    """
    self.domain.init()
    with self.domain.domain_context():
        # Ping before creating the schema: under ``-W error`` the warning
        # raises, and a raise here must leave no tables for teardown().
        for name, broker in self.domain.brokers.items():
            if not broker.ping():
                warnings.warn(
                    f"{_describe_broker(name, broker)} did not answer a "
                    "ping. Tests that publish to it will fail, and the "
                    "per-test reset cannot clear it.",
                    UserWarning,
                    stacklevel=2,
                )

        self.domain.setup_database()
```

## teardown

```
teardown() -> None
```

Drop the database schema of every configured provider, then close the domain.

Closing releases the domain's folder, so a later fixture can build a new `Domain` on the same folder.

Source code in `src/protean/integrations/pytest/testbed.py`

```
def teardown(self) -> None:
    """Drop the database schema of every configured provider, then close the domain.

    Closing releases the domain's folder, so a later fixture can build a
    new ``Domain`` on the same folder.
    """
    try:
        with self.domain.domain_context():
            self.domain.drop_database()
    finally:
        self.domain.close()
```

## domain_context

```
domain_context() -> Iterator[Domain]
```

Push the domain context for one test, then reset the data stores and pop.

Inside the block, `current_domain` resolves to this domain. On exit, the method resets all data in this fixture's domain (its providers, brokers and event store), then pops the context. The context is popped even when a reset raises.

A test that leaves another domain's context pushed still fails with `AssertionError: Popped wrong domain context`. Before the method raises that error, it pops the leaked contexts and this fixture's context. Later tests then start from the stack this fixture found.

Source code in `src/protean/integrations/pytest/testbed.py`

```
@contextmanager
def domain_context(self) -> Iterator[Domain]:
    """Push the domain context for one test, then reset the data stores and pop.

    Inside the block, ``current_domain`` resolves to this domain. On exit, the
    method resets all data in this fixture's domain (its providers, brokers and
    event store), then pops the context. The context is popped even when a
    reset raises.

    A test that leaves another domain's context pushed still fails with
    ``AssertionError: Popped wrong domain context``. Before the method raises
    that error, it pops the leaked contexts and this fixture's context. Later
    tests then start from the stack this fixture found.
    """
    ctx = self.domain.domain_context()
    ctx.push()

    try:
        yield self.domain
    finally:
        try:
            for provider in self.domain.databases.values():
                provider.clear()

            for broker in self.domain.brokers.values():
                broker.clear()

            self.domain._require_event_store().clear()
        finally:
            try:
                ctx.pop()
            except AssertionError:
                _pop_through(ctx)
                raise
```
