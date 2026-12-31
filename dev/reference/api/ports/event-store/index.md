# EventStorePort

Event store interface for event-sourced persistence. Every event store adapter (Memory, MessageDB, etc.) implements `EventStorePort`, and `domain.event_store` is the `EventStore` service that calls it.

See [Event Store Adapters](https://docs.proteanhq.com/dev/reference/adapters/eventstore/index.md) for concrete adapter configuration, and [Write an Event-Store Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/event-store/index.md) for a worked adapter that implements this Port.

______________________________________________________________________

## EventStorePort

The `typing.Protocol` every event store adapter implements. The `EventStore` service builds the event store's reads, writes, aggregate loading and snapshots on these members.

Bases: `Protocol`

The operations an event-store adapter implements.

Every read includes the row at `position`. A stream read pages by the stream `position`. A category read and an all read page by `global_position` (ADR-0024). A category read returns only streams whose category equals `category` exactly, and never a snapshot stream (`<category>:snapshot-<id>`).

Source code in `src/protean/port/event_store.py`

```
def __init__(
    self, name: str, domain: Domain, config: Mapping[str, Any]
) -> None: ...
```

## capabilities

```
capabilities: EventStoreCapabilities
```

The guarantees this event store makes.

## write_message

```
write_message(stream_name: str, message_type: str, data: Mapping[str, Any], metadata: Mapping[str, Any] | None = None, expected_version: int | None = None) -> int | None
```

Append a message to `stream_name` and return its stream position.

A store can hold the message until the active Unit of Work commits. It then returns `None`, and the commit assigns the position. The memory and Message DB stores always return the position.

| RAISES                 | DESCRIPTION                                                                                                                                                   |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ExpectedVersionError` | expected_version is given and is not the stream's current version. Nothing is written. When the store holds the message, the Unit of Work's commit raises it. |

Source code in `src/protean/port/event_store.py`

```
@abstractmethod
def write_message(
    self,
    stream_name: str,
    message_type: str,
    data: Mapping[str, Any],
    metadata: Mapping[str, Any] | None = None,
    expected_version: int | None = None,
) -> int | None:
    """Append a message to ``stream_name`` and return its stream position.

    A store can hold the message until the active Unit of Work commits. It
    then returns ``None``, and the commit assigns the position. The memory
    and Message DB stores always return the position.

    Raises:
        ExpectedVersionError: ``expected_version`` is given and is not the
            stream's current version. Nothing is written. When the store
            holds the message, the Unit of Work's commit raises it.
    """
```

## get_stream_messages

```
get_stream_messages(stream_name: str, position: int = 0, limit: int = 1000) -> list[RawMessage]
```

Return up to `limit` rows of one stream from stream `position`.

Source code in `src/protean/port/event_store.py`

```
@abstractmethod
def get_stream_messages(
    self, stream_name: str, position: int = 0, limit: int = 1000
) -> list[RawMessage]:
    """Return up to ``limit`` rows of one stream from stream ``position``."""
```

## get_category_messages

```
get_category_messages(category: str, position: int = 0, limit: int = 1000, *, consumer_group_member: int | None = None, consumer_group_size: int | None = None) -> list[RawMessage]
```

Return up to `limit` rows of `category` from `global_position`.

With `consumer_group_member` and `consumer_group_size`, return only the streams that belong to that member of the group.

| RAISES              | DESCRIPTION                                                                                             |
| ------------------- | ------------------------------------------------------------------------------------------------------- |
| `NotSupportedError` | A consumer-group argument is given and the adapter does not declare CONSUMER_GROUPS.                    |
| `ValueError`        | The adapter declares CONSUMER_GROUPS, and the call passes only one of the two consumer-group arguments. |

Source code in `src/protean/port/event_store.py`

```
@abstractmethod
def get_category_messages(
    self,
    category: str,
    position: int = 0,
    limit: int = 1000,
    *,
    consumer_group_member: int | None = None,
    consumer_group_size: int | None = None,
) -> list[RawMessage]:
    """Return up to ``limit`` rows of ``category`` from ``global_position``.

    With ``consumer_group_member`` and ``consumer_group_size``, return only
    the streams that belong to that member of the group.

    Raises:
        NotSupportedError: A consumer-group argument is given and the
            adapter does not declare ``CONSUMER_GROUPS``.
        ValueError: The adapter declares ``CONSUMER_GROUPS``, and the call
            passes only one of the two consumer-group arguments.
    """
```

## get_all_messages

```
get_all_messages(position: int = 0, limit: int = 1000) -> list[RawMessage]
```

Return up to `limit` rows of the whole store from `global_position`.

Source code in `src/protean/port/event_store.py`

```
@abstractmethod
def get_all_messages(
    self, position: int = 0, limit: int = 1000
) -> list[RawMessage]:
    """Return up to ``limit`` rows of the whole store from ``global_position``."""
```

## get_last_stream_message

```
get_last_stream_message(stream_name: str) -> RawMessage | None
```

Return the newest row of one stream, or `None` when it is empty.

Source code in `src/protean/port/event_store.py`

```
@abstractmethod
def get_last_stream_message(self, stream_name: str) -> RawMessage | None:
    """Return the newest row of one stream, or ``None`` when it is empty."""
```

## get_last_category_message

```
get_last_category_message(category: str) -> RawMessage | None
```

Return the row of `category` with the highest `global_position`.

Returns `None` when the category is empty.

Source code in `src/protean/port/event_store.py`

```
@abstractmethod
def get_last_category_message(self, category: str) -> RawMessage | None:
    """Return the row of ``category`` with the highest ``global_position``.

    Returns ``None`` when the category is empty.
    """
```

## get_last_message

```
get_last_message() -> RawMessage | None
```

Return the row with the highest `global_position` in the store.

Returns `None` when the store is empty.

Source code in `src/protean/port/event_store.py`

```
@abstractmethod
def get_last_message(self) -> RawMessage | None:
    """Return the row with the highest ``global_position`` in the store.

    Returns ``None`` when the store is empty.
    """
```

## stream_ids

```
stream_ids(category: str) -> list[str]
```

Return the sorted, unique identifiers of the streams in `category`.

A stream `<category>-<id>` gives `<id>`. Snapshot streams are left out.

Source code in `src/protean/port/event_store.py`

```
@abstractmethod
def stream_ids(self, category: str) -> list[str]:
    """Return the sorted, unique identifiers of the streams in ``category``.

    A stream ``<category>-<id>`` gives ``<id>``. Snapshot streams are left
    out.
    """
```

## snapshot_streams

```
snapshot_streams() -> list[str]
```

Return the sorted, unique names of every snapshot stream in the store.

A snapshot stream is one whose name holds `:snapshot-`.

Source code in `src/protean/port/event_store.py`

```
@abstractmethod
def snapshot_streams(self) -> list[str]:
    """Return the sorted, unique names of every snapshot stream in the store.

    A snapshot stream is one whose name holds ``:snapshot-``.
    """
```

## ping

```
ping() -> bool
```

Return whether the store answers. Never raises.

Source code in `src/protean/port/event_store.py`

```
@abstractmethod
def ping(self) -> bool:
    """Return whether the store answers. Never raises."""
```

## health

```
health() -> EventStoreHealth
```

Return the store's health record.

Source code in `src/protean/port/event_store.py`

```
@abstractmethod
def health(self) -> EventStoreHealth:
    """Return the store's health record."""
```

## get_connection

```
get_connection() -> object
```

Return the native client, or `None` for an adapter without one.

Source code in `src/protean/port/event_store.py`

```
@abstractmethod
def get_connection(self) -> object:
    """Return the native client, or ``None`` for an adapter without one."""
```

## clear

```
clear() -> None
```

Delete every message. Test-harness use only.

Source code in `src/protean/port/event_store.py`

```
@abstractmethod
def clear(self) -> None:
    """Delete every message. Test-harness use only."""
```

## close

```
close() -> None
```

Release the store's connections. The default does nothing.

Source code in `src/protean/port/event_store.py`

```
def close(self) -> None:
    """Release the store's connections. The default does nothing."""
    return
```

## create_schema

```
create_schema() -> None
```

Create the store's tables, for a store that declares `SCHEMA_MANAGEMENT`.

The default does nothing.

Source code in `src/protean/port/event_store.py`

```
def create_schema(self) -> None:
    """Create the store's tables, for a store that declares ``SCHEMA_MANAGEMENT``.

    The default does nothing.
    """
    return
```

## drop_schema

```
drop_schema() -> None
```

Drop the store's tables, for a store that declares `SCHEMA_MANAGEMENT`.

The default does nothing.

Source code in `src/protean/port/event_store.py`

```
def drop_schema(self) -> None:
    """Drop the store's tables, for a store that declares ``SCHEMA_MANAGEMENT``.

    The default does nothing.
    """
    return
```

______________________________________________________________________

## EventStoreCapabilities

The guarantees an event store declares on its `capabilities` property.

Bases: `Flag`

The guarantees an event store makes.

Each event store declares its flags on `capabilities`. Check a guarantee with `EventStoreCapabilities.DURABLE in store.capabilities`.

## WRITE

```
WRITE = auto()
```

Appends of a message, which return its stream position, or `None` when the store holds the message.

## READ_STREAM

```
READ_STREAM = auto()
```

Reads of one stream by stream position.

## READ_CATEGORY

```
READ_CATEGORY = auto()
```

Reads of a category by global position, including the start position.

## READ_ALL

```
READ_ALL = auto()
```

Reads of the whole store by global position, including the start position.

## EXPECTED_VERSION

```
EXPECTED_VERSION = auto()
```

A write with a stale expected version raises and writes nothing.

## CATEGORY_COMMIT_ORDER

```
CATEGORY_COMMIT_ORDER = auto()
```

Writes to a category become visible in position order.

## CONSUMER_GROUPS

```
CONSUMER_GROUPS = auto()
```

A category read can be split across the members of a group.

## DURABLE

```
DURABLE = auto()
```

Messages survive a process restart.

## SCHEMA_MANAGEMENT

```
SCHEMA_MANAGEMENT = auto()
```

The store creates and drops its own tables.

______________________________________________________________________

## RawMessage

The row an event store returns from a read.

Bases: `TypedDict`

One row as an event store returns it.

`position` is the row's place in its stream, from 0 with no gaps until `protean eventstore prune` deletes rows from the stream. `global_position` is its place in the whole store and may have gaps. A snapshot row has `type == "SNAPSHOT"` and `metadata` of `None`.

______________________________________________________________________

## EventStoreHealth

What `health()` reports: whether the store answered, and its connection pool counts when the store has a pool.

The health of an event store.

`reachable` is the result of `ping()`. `pool` describes the adapter's connection pool, or is `None` for an adapter without one or whose pool does not exist yet.

______________________________________________________________________

## EventStore

The service that `domain.event_store` returns. It holds the domain's adapter and provides reads, writes, aggregate loading, snapshots, causation tracing and the integrity check.

The framework's view of the domain's event-store adapter.

`domain.event_store` returns one, and `domain.init()` builds its adapter.

| PARAMETER | DESCRIPTION                                                          |
| --------- | -------------------------------------------------------------------- |
| `domain`  | The domain whose configuration names the adapter. **TYPE:** `Domain` |

| RAISES               | DESCRIPTION                                                                                                                                                                                                            |
| -------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ConfigurationError` | A method that needs the adapter runs before domain.init() builds it. The error carries the code CONFIG_EVENT_STORE_NOT_INITIALIZED. close and the static category need no adapter and do not raise ConfigurationError. |

Source code in `src/protean/infra/event_store.py`

```
def __init__(self, domain: Domain) -> None:
    self.domain: Domain = domain
    self._adapter: EventStorePort | None = None
```

## capabilities

```
capabilities: EventStoreCapabilities
```

The guarantees the adapter makes.

## close

```
close() -> None
```

Close the adapter and release its connections.

The service keeps its reference to the adapter, so a test can still use the domain after `Engine.shutdown()`.

Source code in `src/protean/infra/event_store.py`

```
def close(self) -> None:
    """Close the adapter and release its connections.

    The service keeps its reference to the adapter, so a test can still use
    the domain after ``Engine.shutdown()``.
    """
    if self._adapter is not None:
        self._adapter.close()
        logger.debug("Event store closed")
```

## clear

```
clear() -> None
```

Delete every message. Test-harness use only.

Source code in `src/protean/infra/event_store.py`

```
def clear(self) -> None:
    """Delete every message. Test-harness use only."""
    self._require_adapter().clear()
```

## ping

```
ping() -> bool
```

Return whether the store answers.

Source code in `src/protean/infra/event_store.py`

```
def ping(self) -> bool:
    """Return whether the store answers."""
    return self._require_adapter().ping()
```

## health

```
health() -> EventStoreHealth
```

Return the store's health record.

Source code in `src/protean/infra/event_store.py`

```
def health(self) -> EventStoreHealth:
    """Return the store's health record."""
    return self._require_adapter().health()
```

## get_connection

```
get_connection() -> object
```

Return the adapter's native client, or `None` for an adapter without one.

Source code in `src/protean/infra/event_store.py`

```
def get_connection(self) -> object:
    """Return the adapter's native client, or `None` for an adapter without one."""
    return self._require_adapter().get_connection()
```

## category

```
category(stream: str) -> str
```

Return the category of `stream`: the part before the first `-`.

Returns `""` for an empty or `None` stream name.

Source code in `src/protean/infra/event_store.py`

```
@staticmethod
def category(stream: str) -> str:
    """Return the category of ``stream``: the part before the first ``-``.

    Returns ``""`` for an empty or ``None`` stream name.
    """
    if not stream:
        return ""

    stream_category, _, _ = stream.partition("-")
    return stream_category
```

## read

```
read(stream: str, position: int = 0, limit: int = 1000) -> list[Message]
```

Return up to `limit` messages of `stream` from `position`.

`stream` is `$all`, a category, or a `category-id` stream. Snapshot rows count toward `limit` and are left out of the result.

Source code in `src/protean/infra/event_store.py`

```
def read(self, stream: str, position: int = 0, limit: int = 1000) -> list[Message]:
    """Return up to ``limit`` messages of ``stream`` from ``position``.

    ``stream`` is ``$all``, a category, or a ``category-id`` stream. Snapshot
    rows count toward ``limit`` and are left out of the result.
    """
    messages, _ = self._read_with_snapshot_positions(
        stream, position=position, limit=limit
    )
    return messages
```

## read_all

```
read_all(stream: str = '$all', *, page_size: int = 1000) -> Iterator[Message]
```

Yield every message in `stream`, reading the store page by page.

A single `read` returns at most `limit` rows. A projection rebuild or a backup needs every row and calls this method. Memory use stays bounded whatever the size of the stream. Snapshot rows are skipped, so only events and commands are yielded.

| PARAMETER   | DESCRIPTION                                                                      |
| ----------- | -------------------------------------------------------------------------------- |
| `stream`    | $all, a category, or a category-id stream. **TYPE:** `str` **DEFAULT:** `'$all'` |
| `page_size` | Rows to read from the store per page. **TYPE:** `int` **DEFAULT:** `1000`        |

| YIELDS    | DESCRIPTION                                              |
| --------- | -------------------------------------------------------- |
| `Message` | Every Message in stream, in read order, with no gaps and |
| `Message` | no duplicates across page boundaries.                    |

| RAISES                | DESCRIPTION                           |
| --------------------- | ------------------------------------- |
| `IncorrectUsageError` | A stored row is missing its position. |

Source code in `src/protean/infra/event_store.py`

```
def read_all(
    self, stream: str = "$all", *, page_size: int = 1000
) -> Iterator[Message]:
    """Yield every message in ``stream``, reading the store page by page.

    A single ``read`` returns at most ``limit`` rows. A projection rebuild or
    a backup needs every row and calls this method.
    Memory use stays bounded whatever the size of the stream. Snapshot rows
    are skipped, so only events and commands are yielded.

    Args:
        stream: ``$all``, a category, or a ``category-id`` stream.
        page_size: Rows to read from the store per page.

    Yields:
        Every `Message` in ``stream``, in read order, with no gaps and
        no duplicates across page boundaries.

    Raises:
        IncorrectUsageError: A stored row is missing its position.
    """
    for raw_message in self._read_all_raw(stream, page_size=page_size):
        yield Message.deserialize(raw_message)
```

## read_last_message

```
read_last_message(stream: str) -> Message | None
```

Return the newest event or command of `stream`, or `None`.

Source code in `src/protean/infra/event_store.py`

```
def read_last_message(self, stream: str) -> Message | None:
    """Return the newest event or command of ``stream``, or ``None``."""
    raw_message = self._read_last_raw(stream)
    if raw_message is None:
        return None

    # A snapshot row has no metadata and raises on deserialize. Only a
    # ``$all`` read, such as outbox reconciliation, can end on one. A stream
    # or category read filters to ``{category}-`` and never sees a
    # ``{category}:snapshot-`` row.
    if _is_snapshot_row(raw_message):
        raw_message = self._last_non_snapshot_message(stream, raw_message)
        if raw_message is None:
            return None

    return Message.deserialize(raw_message)
```

## category_head_position

```
category_head_position(category: str) -> int
```

Return the `global_position` of the newest row in `category`.

For `$all` the row can be a snapshot row, because this reads raw rows and skips nothing.

Subscription lag monitoring uses it to find how far a subscription is behind the head of its category.

| PARAMETER  | DESCRIPTION                                                                                                                                                |
| ---------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `category` | A category, such as test::user, or $all for the whole store. A stream name, such as test::user-1, gives the newest row of that one stream. **TYPE:** `str` |

| RETURNS | DESCRIPTION                                           |
| ------- | ----------------------------------------------------- |
| `int`   | The global_position of the newest row, or -1 when the |
| `int`   | category has no rows.                                 |

Source code in `src/protean/infra/event_store.py`

```
def category_head_position(self, category: str) -> int:
    """Return the ``global_position`` of the newest row in ``category``.

    For ``$all`` the row can be a snapshot row, because this reads raw rows
    and skips nothing.

    Subscription lag monitoring uses it to find how far a subscription is
    behind the head of its category.

    Args:
        category: A category, such as ``test::user``, or ``$all`` for the
            whole store. A stream name, such as ``test::user-1``, gives
            the newest row of that one stream.

    Returns:
        The ``global_position`` of the newest row, or ``-1`` when the
        category has no rows.
    """
    # A subscription whose category names one stream passes that stream
    # here. Message DB finds no category of that name, so a name with a
    # ``-`` reads the one stream.
    message = self._read_last_raw(category)
    return message["global_position"] if message else -1
```

## append

```
append(message_object: BaseEvent | BaseCommand) -> int | None
```

Write an event or command to its stream and return its stream position.

Returns `None` when the adapter holds the message to write when the active Unit of Work commits.

| RAISES                 | DESCRIPTION                                                                                                |
| ---------------------- | ---------------------------------------------------------------------------------------------------------- |
| `ExpectedVersionError` | When the message carries an expected version that is not the stream's current version. Nothing is written. |

Source code in `src/protean/infra/event_store.py`

```
def append(self, message_object: BaseEvent | BaseCommand) -> int | None:
    """Write an event or command to its stream and return its stream position.

    Returns ``None`` when the adapter holds the message to write when the
    active Unit of Work commits.

    Raises:
        ExpectedVersionError: When the message carries an expected version
            that is not the stream's current version. Nothing is written.
    """
    adapter = self._require_adapter()
    tracer = self.domain.tracer

    with tracer.start_as_current_span(
        "protean.event_store.append",
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        message = Message.from_domain_object(message_object)
        assert message.metadata is not None, "Message metadata cannot be None"

        stream = message.metadata.headers.stream
        message_type = message.metadata.headers.type
        assert stream is not None, "Message stream cannot be None"
        assert message_type is not None, "Message type cannot be None"

        span.set_attribute("protean.event_store.stream", stream)
        span.set_attribute("protean.event_store.message_type", message_type)

        try:
            position = adapter.write_message(
                stream,
                message_type,
                message.data,
                metadata=message.metadata.to_dict(),
                expected_version=message.metadata.domain.expected_version
                if message.metadata.domain
                else None,
            )

            if position is not None:
                span.set_attribute("protean.event_store.position", position)
            return position
        except Exception as exc:  # marks the span as failed, then re-raises
            set_span_error(span, exc)
            raise
```

## load_aggregate

```
load_aggregate(part_of: type[BaseAggregate], identifier: str, *, at_version: int | None = None, as_of: datetime | None = None) -> BaseAggregate | None
```

Load an aggregate by replaying its events.

By default, rebuilds the aggregate in its current (latest) state. When `at_version` or `as_of` is given, rebuilds its state at that point in history.

| PARAMETER    | DESCRIPTION                                                                                                               |
| ------------ | ------------------------------------------------------------------------------------------------------------------------- |
| `part_of`    | The EventSourced Aggregate's class. **TYPE:** `type[BaseAggregate]`                                                       |
| `identifier` | Unique aggregate identifier. **TYPE:** `str`                                                                              |
| `at_version` | Reconstitute to this exact version (0-indexed). Version 0 is the state after the first event. **TYPE:** \`int             |
| `as_of`      | Reconstitute the aggregate as of this timestamp. Only events written on or before as_of are applied. **TYPE:** \`datetime |

| RETURNS         | DESCRIPTION |
| --------------- | ----------- |
| \`BaseAggregate | None\`      |

| RAISES                | DESCRIPTION                                                                                                                                                                                                                                                                                                         |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ObjectNotFoundError` | If at_version is past the aggregate's latest version, or no event was written on or before as_of. Also when the version asked for needs events that protean eventstore prune deleted and no snapshot covers it.                                                                                                     |
| `ValidationError`     | If the identifier field holds a UUID and identifier is not a UUID, or if it is the added id on an integer domain and identifier is neither an int nor digit text. An identifier of None does not raise it. Also if the rebuilt aggregate fails a field check or a post invariant. The load then writes no snapshot. |

Source code in `src/protean/infra/event_store.py`

```
def load_aggregate(
    self,
    part_of: type[BaseAggregate],
    identifier: str,
    *,
    at_version: int | None = None,
    as_of: datetime | None = None,
) -> BaseAggregate | None:
    """Load an aggregate by replaying its events.

    By default, rebuilds the aggregate in its current (latest) state. When
    ``at_version`` or ``as_of`` is given, rebuilds its state at that point
    in history.

    Args:
        part_of: The EventSourced Aggregate's class.
        identifier: Unique aggregate identifier.
        at_version: Reconstitute to this exact version (0-indexed).
            Version 0 is the state after the first event.
        as_of: Reconstitute the aggregate as of this timestamp.
            Only events written on or before ``as_of`` are applied.

    Returns:
        The aggregate, or ``None`` when its stream holds no events.

    Raises:
        ObjectNotFoundError: If ``at_version`` is past the aggregate's latest
            version, or no event was written on or before ``as_of``. Also
            when the version asked for needs events that ``protean
            eventstore prune`` deleted and no snapshot covers it.
        ValidationError: If the identifier field holds a ``UUID`` and
            ``identifier`` is not a UUID, or if it is the added ``id`` on an
            ``integer`` domain and ``identifier`` is neither an ``int`` nor
            digit text. An ``identifier`` of ``None`` does not raise it. Also
            if the rebuilt aggregate fails a field check or a ``post``
            invariant. The load then writes no snapshot.
    """
    # The stream name carries the identity's canonical text, so upper-case
    # UUID text finds the same stream.
    identifier = identity_value(id_field(part_of), identifier)
    if as_of is not None:
        return self._load_aggregate_as_of(part_of, identifier, as_of)
    if at_version is not None:
        return self._load_aggregate_at_version(part_of, identifier, at_version)
    return self._load_aggregate_current(part_of, identifier)
```

## create_snapshot

```
create_snapshot(part_of: type[BaseAggregate], identifier: str) -> bool
```

Create a snapshot for a specific event-sourced aggregate instance.

Rebuilds the aggregate from its full event stream and writes its current state to the snapshot stream. The snapshot is written whatever the snapshot threshold.

| PARAMETER    | DESCRIPTION                                                       |
| ------------ | ----------------------------------------------------------------- |
| `part_of`    | The EventSourced Aggregate class. **TYPE:** `type[BaseAggregate]` |
| `identifier` | Unique aggregate identifier. **TYPE:** `str`                      |

| RETURNS | DESCRIPTION                     |
| ------- | ------------------------------- |
| `bool`  | True if a snapshot was created. |

| RAISES                | DESCRIPTION                                                                                                                                                                                                                                                                                                    |
| --------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | If the aggregate is not event-sourced.                                                                                                                                                                                                                                                                         |
| `ObjectNotFoundError` | If no events exist for the given identifier, or protean eventstore prune has trimmed its stream.                                                                                                                                                                                                               |
| `ValidationError`     | If the identifier field holds a UUID and identifier is not a UUID, or if it is the added id on an integer domain and identifier is neither an int nor digit text. An identifier of None does not raise it. Also if the rebuilt aggregate fails a field check or a post invariant. No snapshot is then written. |

Source code in `src/protean/infra/event_store.py`

```
def create_snapshot(self, part_of: type[BaseAggregate], identifier: str) -> bool:
    """Create a snapshot for a specific event-sourced aggregate instance.

    Rebuilds the aggregate from its full event stream and writes its current
    state to the snapshot stream. The snapshot is written whatever the
    snapshot threshold.

    Args:
        part_of: The EventSourced Aggregate class.
        identifier: Unique aggregate identifier.

    Returns:
        True if a snapshot was created.

    Raises:
        IncorrectUsageError: If the aggregate is not event-sourced.
        ObjectNotFoundError: If no events exist for the given identifier,
            or ``protean eventstore prune`` has trimmed its stream.
        ValidationError: If the identifier field holds a ``UUID`` and
            ``identifier`` is not a UUID, or if it is the added ``id`` on an
            ``integer`` domain and ``identifier`` is neither an ``int`` nor
            digit text. An ``identifier`` of ``None`` does not raise it. Also
            if the rebuilt aggregate fails a field check or a ``post``
            invariant. No snapshot is then written.
    """
    self._require_adapter()
    if not part_of.meta_.is_event_sourced:
        raise IncorrectUsageError(
            f"`{part_of.__name__}` is not an event-sourced aggregate"
        )

    identifier = identity_value(id_field(part_of), identifier)
    aggregate = part_of.from_events(self._full_stream_events(part_of, identifier))
    self._write_snapshot(part_of, identifier, aggregate)

    return True
```

## create_snapshots

```
create_snapshots(part_of: type[BaseAggregate]) -> int
```

Create snapshots for all instances of an event-sourced aggregate.

Discovers all unique aggregate identifiers in the stream category, then creates a snapshot for each. A stream that `protean eventstore prune` has trimmed keeps its snapshot, is logged as a warning, and is left out of the count. So is a stream whose rebuilt aggregate fails a field check or a `post` invariant, or whose invariant raises any other error in that check, and a stream whose `@apply` handler raises `ValidationError` or `ObjectNotFoundError`. Any other error that a handler raises ends the run.

| PARAMETER | DESCRIPTION                                                      |
| --------- | ---------------------------------------------------------------- |
| `part_of` | The EventSourced Aggregate class **TYPE:** `type[BaseAggregate]` |

| RETURNS | DESCRIPTION                  |
| ------- | ---------------------------- |
| `int`   | Number of snapshots created. |

| RAISES                | DESCRIPTION                            |
| --------------------- | -------------------------------------- |
| `IncorrectUsageError` | If the aggregate is not event-sourced. |

Source code in `src/protean/infra/event_store.py`

```
def create_snapshots(self, part_of: type[BaseAggregate]) -> int:
    """Create snapshots for all instances of an event-sourced aggregate.

    Discovers all unique aggregate identifiers in the stream category,
    then creates a snapshot for each. A stream that ``protean eventstore
    prune`` has trimmed keeps its snapshot, is logged as a warning, and is
    left out of the count. So is a stream whose rebuilt aggregate fails a
    field check or a ``post`` invariant, or whose invariant raises any other
    error in that check, and a stream whose ``@apply`` handler raises
    ``ValidationError`` or ``ObjectNotFoundError``. Any other error that a
    handler raises ends the run.

    Args:
        part_of: The EventSourced Aggregate class

    Returns:
        Number of snapshots created.

    Raises:
        IncorrectUsageError: If the aggregate is not event-sourced.
    """
    adapter = self._require_adapter()
    if not part_of.meta_.is_event_sourced:
        raise IncorrectUsageError(
            f"`{part_of.__name__}` is not an event-sourced aggregate"
        )

    identifiers = adapter.stream_ids(part_of.meta_.stream_category)

    # With ``fact_events`` on, persisting also writes ``{category}-fact-{id}``
    # streams in the same category. These streams hold fact events, and the
    # aggregate has no ``@apply`` handler for them. For an aggregate with
    # ``fact_events`` on, the filter also skips an ordinary instance whose
    # identifier starts with ``fact-``.
    if part_of.meta_.fact_events:
        identifiers = [
            identifier
            for identifier in identifiers
            if not _is_fact_stream_identifier(identifier)
        ]

    count = 0
    for identifier in identifiers:
        count += self._create_snapshot_or_warn(part_of, identifier)

    return count
```

## trace_causation

```
trace_causation(message_id: str | Message) -> list[Message]
```

Return the causation chain from the root message down to `message_id`.

| PARAMETER    | DESCRIPTION                                                                   |
| ------------ | ----------------------------------------------------------------------------- |
| `message_id` | A Protean message ID string (headers.id) or a Message object. **TYPE:** \`str |

| RETURNS         | DESCRIPTION                                                       |
| --------------- | ----------------------------------------------------------------- |
| `list[Message]` | Message objects in causal order, root first and the given message |
| `list[Message]` | last. Empty when message_id is a Message the store does not       |
| `list[Message]` | hold.                                                             |

| RAISES       | DESCRIPTION                                                                                                                                                                   |
| ------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ValueError` | message_id is a string that no message in the store has, or a Message with no headers.id. The method never looks up a Message, so one the store does not hold raises nothing. |

Source code in `src/protean/infra/event_store.py`

```
def trace_causation(self, message_id: str | Message) -> list[Message]:
    """Return the causation chain from the root message down to ``message_id``.

    Args:
        message_id: A Protean message ID string (``headers.id``) or
            a `Message` object.

    Returns:
        `Message` objects in causal order, root first and the given message
        last. Empty when ``message_id`` is a `Message` the store does not
        hold.

    Raises:
        ValueError: ``message_id`` is a string that no message in the
            store has, or a `Message` with no ``headers.id``. The method
            never looks up a `Message`, so one the store does not hold
            raises nothing.
    """
    return causation.trace_causation(self._require_adapter(), message_id)
```

## trace_effects

```
trace_effects(message_id: str | Message, *, recursive: bool = True) -> list[Message]
```

Return the messages caused by `message_id`.

| PARAMETER    | DESCRIPTION                                                                                                                |
| ------------ | -------------------------------------------------------------------------------------------------------------------------- |
| `message_id` | A Protean message ID string (headers.id) or a Message object. **TYPE:** \`str                                              |
| `recursive`  | True returns the full subtree of effects, and False returns only the direct children. **TYPE:** `bool` **DEFAULT:** `True` |

| RETURNS         | DESCRIPTION                                                |
| --------------- | ---------------------------------------------------------- |
| `list[Message]` | Message objects caused by the given message, ordered by    |
| `list[Message]` | global_position. The given message itself is not included. |

| RAISES       | DESCRIPTION                                                                                                                                                                   |
| ------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ValueError` | message_id is a string that no message in the store has, or a Message with no headers.id. The method never looks up a Message, so one the store does not hold raises nothing. |

Source code in `src/protean/infra/event_store.py`

```
def trace_effects(
    self, message_id: str | Message, *, recursive: bool = True
) -> list[Message]:
    """Return the messages caused by ``message_id``.

    Args:
        message_id: A Protean message ID string (``headers.id``) or
            a `Message` object.
        recursive: ``True`` returns the full subtree of effects, and
            ``False`` returns only the direct children.

    Returns:
        `Message` objects caused by the given message, ordered by
        ``global_position``. The given message itself is not included.

    Raises:
        ValueError: ``message_id`` is a string that no message in the
            store has, or a `Message` with no ``headers.id``. The method
            never looks up a `Message`, so one the store does not hold
            raises nothing.
    """
    return causation.trace_effects(
        self._require_adapter(), message_id, recursive=recursive
    )
```

## build_causation_tree

```
build_causation_tree(correlation_id: str) -> CausationNode | None
```

Build the full causation tree for `correlation_id`.

| RETURNS         | DESCRIPTION |
| --------------- | ----------- |
| \`CausationNode | None\`      |
| \`CausationNode | None\`      |

Source code in `src/protean/infra/event_store.py`

```
def build_causation_tree(self, correlation_id: str) -> CausationNode | None:
    """Build the full causation tree for ``correlation_id``.

    Returns:
        Root [`CausationNode`][protean.infra.causation.CausationNode] with
        children, or ``None`` if no messages found.
    """
    return causation.build_causation_tree(self._require_adapter(), correlation_id)
```

## verify

```
verify() -> IntegrityReport
```

Check the store's internal invariants and report every violation.

Reads the whole store and changes nothing. See protean.infra.integrity.verify for the invariants it checks.

| RETURNS           | DESCRIPTION                                           |
| ----------------- | ----------------------------------------------------- |
| `IntegrityReport` | An IntegrityReport of                                 |
| `IntegrityReport` | the violations found. ok is True when there are none. |

Source code in `src/protean/infra/event_store.py`

```
def verify(self) -> IntegrityReport:
    """Check the store's internal invariants and report every violation.

    Reads the whole store and changes nothing. See
    [`protean.infra.integrity.verify`][protean.infra.integrity.verify] for
    the invariants it checks.

    Returns:
        An [`IntegrityReport`][protean.infra.integrity.IntegrityReport] of
        the violations found. ``ok`` is ``True`` when there are none.
    """
    return integrity.verify(self._require_adapter())
```

______________________________________________________________________

## CausationNode

Tree node that `build_causation_tree()` returns. Each node is one message from the group that shares a `correlation_id`.

| Attribute         | Type                  | Description                                                  |
| ----------------- | --------------------- | ------------------------------------------------------------ |
| `message_id`      | `str`                 | The message's `headers.id`                                   |
| `message_type`    | `str`                 | The message's type string, such as `Shipping.OrderPlaced.v1` |
| `kind`            | `str`                 | `"EVENT"` or `"COMMAND"`                                     |
| `stream`          | `str`                 | The stream name                                              |
| `time`            | \`str                 | None\`                                                       |
| `global_position` | \`int                 | None\`                                                       |
| `children`        | `list[CausationNode]` | Messages caused by this message, in `global_position` order  |
| `handler`         | \`str                 | None\`                                                       |
| `duration_ms`     | \`float               | None\`                                                       |
| `delta_ms`        | \`float               | None\`                                                       |

`build_causation_tree()` leaves `handler`, `duration_ms` and `delta_ms` as `None`. The Observatory fills them in.

One message in a causation tree, with the messages it caused as `children`.

______________________________________________________________________

## verify

The integrity check that `domain.event_store.verify()` runs. Pass it an adapter to check one that is not the domain's.

Check the store's internal invariants and report every violation.

Reads the whole store through `$all`. Then reads each snapshot stream that `snapshot_streams()` lists and `$all` left out. Changes nothing. Checks that:

- every row carries `id`, `stream_name` and `position`,
- each stream's `position` runs from 0 with no gaps,
- `global_position` strictly increases across the store,
- message ids are unique,
- every row outside a snapshot stream has a body that is an object (`data` is a dict, not NULL, an array or a scalar),
- each snapshot stream holds a well-formed snapshot whose `_version` is not past the head of its aggregate stream.

A corrupt row, such as one missing a required field, a message with a NULL or non-object body or a snapshot with a non-integer `_version`, is reported as a violation and never skipped. A NULL or non-object body is reported as `malformed_message` and still counts as its stream's position. A row the adapter cannot decode, such as invalid JSON in a SQLite column, makes the adapter's read raise, and `verify` raises.

A snapshot stream has a name such as `shop::order:snapshot-1`. When `$all` returns `shop::snapshot-1`, a stream of an aggregate named `Snapshot`, `verify` checks and counts it as an event stream. `message_count` and `stream_count` leave out snapshot streams on every adapter.

Events a Unit of Work holds until commit are not in the store, so a snapshot written in the same Unit of Work can read as ahead of its stream.

Source code in `src/protean/infra/integrity.py`

```
def verify(adapter: EventStorePort) -> IntegrityReport:
    """Check the store's internal invariants and report every violation.

    Reads the whole store through ``$all``. Then reads each snapshot stream
    that ``snapshot_streams()`` lists and ``$all`` left out. Changes nothing.
    Checks that:

    - every row carries ``id``, ``stream_name`` and ``position``,
    - each stream's ``position`` runs from 0 with no gaps,
    - ``global_position`` strictly increases across the store,
    - message ids are unique,
    - every row outside a snapshot stream has a body that is an
      object (``data`` is a dict, not NULL, an array or a scalar),
    - each snapshot stream holds a well-formed snapshot whose
      ``_version`` is not past the head of its aggregate stream.

    A corrupt row, such as one missing a required field, a message with a
    NULL or non-object body or a snapshot with a non-integer ``_version``,
    is reported as a violation and never skipped. A NULL or non-object body
    is reported as ``malformed_message`` and still counts as its stream's
    position. A row the adapter cannot decode, such as invalid JSON in a
    SQLite column, makes the adapter's read raise, and ``verify`` raises.

    A snapshot stream has a name such as ``shop::order:snapshot-1``. When
    ``$all`` returns ``shop::snapshot-1``, a stream of an aggregate named
    ``Snapshot``, ``verify`` checks and counts it as an event stream.
    ``message_count`` and ``stream_count`` leave out snapshot streams on every
    adapter.

    Events a Unit of Work holds until commit are not in the store, so a
    snapshot written in the same Unit of Work can read as ahead of its stream.
    """
    violations: list[IntegrityViolation] = []

    seen_ids: set[str] = set()
    prev_global_position: int | None = None
    # Per stream: the last position seen and the highest position. Within the
    # ``global_position`` scan, a stream's rows arrive in position order.
    last_position: dict[str, int] = {}
    stream_head: dict[str, int] = {}
    # Per snapshot stream: the ``_version`` of its most recent snapshot.
    snapshot_version: dict[str, int] = {}
    # Every stream the scan returned, including one with only malformed rows,
    # which never reaches ``stream_head``.
    scanned_streams: set[str] = set()

    message_count = 0
    # Scan raw rows: ``read_all`` leaves out snapshot rows and raises on
    # malformed rows, and this check must inspect both.
    for msg in _iter_all_messages(adapter):
        stream = msg.get("stream_name")
        position = msg.get("position")
        global_position = msg.get("global_position")
        message_id = msg.get("id")

        # The order check runs before the malformed-row guard can ``continue``. A
        # malformed row can also break the order, and ``verify`` reports every
        # violation. Every row from ``$all`` carries a ``global_position``,
        # because the read filters ``>= position``.
        assert global_position is not None  # read-contract guarantee (mypy)
        violation = _global_order_violation(
            stream, position, global_position, prev_global_position
        )
        if violation is not None:
            violations.append(violation)
        prev_global_position = global_position
        if stream is not None:
            scanned_streams.add(stream)
        if stream is None or not _is_snapshot_stream(stream):
            message_count += 1

        # The remaining checks need the required fields. On a row without them,
        # the checks would crash or report a false gap.
        violation = _missing_fields_violation(msg, stream, position)
        if violation is not None:
            violations.append(violation)
            continue

        # The guard above leaves only rows with the required fields. The assert
        # narrows their raw ``Any | None`` values for mypy.
        assert message_id is not None and stream is not None and position is not None

        violations.extend(
            _identity_and_position_violations(
                message_id,
                stream,
                position,
                seen_ids,
                last_position,
                stream_head,
            )
        )

        violation = _check_body(msg, stream, position, snapshot_version)
        if violation is not None:
            violations.append(violation)

    violations.extend(
        _unscanned_snapshot_violations(
            adapter, scanned_streams, snapshot_version, seen_ids
        )
    )
    violations.extend(_snapshot_violations(adapter, snapshot_version, stream_head))

    return IntegrityReport(
        message_count=message_count,
        stream_count=sum(not _is_snapshot_stream(stream) for stream in stream_head),
        violations=tuple(violations),
    )
```

______________________________________________________________________

## IntegrityReport

The result of `verify()`, and the `data` payload of `protean eventstore verify --json`.

The result of verify.

`message_count` counts every scanned message outside a snapshot stream. `stream_count` counts the other streams that held at least one message with both an `id` and a `position`. `ok` is `True` exactly when the report holds no violations. The shape of `as_dict()`, with `ok`, is the stable contract of `protean eventstore verify --json`.

## ok

```
ok: bool
```

Whether the scan found no violations.

## as_dict

```
as_dict() -> dict[str, Any]
```

Return the `data` payload of `--json` output, with `ok`.

Source code in `src/protean/infra/integrity.py`

```
def as_dict(self) -> dict[str, Any]:
    """Return the ``data`` payload of ``--json`` output, with ``ok``."""
    # ``dataclasses.asdict`` leaves out the ``ok`` property.
    return {
        "ok": self.ok,
        "message_count": self.message_count,
        "stream_count": self.stream_count,
        "violations": [asdict(v) for v in self.violations],
    }
```

______________________________________________________________________

## IntegrityViolation

One broken invariant that `verify()` found.

One break of an internal invariant of the event store.

`kind` names the invariant that broke. `stream` and `position` name where the store breaks it. Either is `None` when the violation belongs to no single stream or position. `detail` is an explanation for a person to read.

______________________________________________________________________

## ViolationKind

The kinds of `IntegrityViolation`. Each value is the string that `--json` writes.

Bases: `StrEnum`

The kind of an IntegrityViolation.

Each value is a stable machine token in the `protean eventstore verify --json` output.
