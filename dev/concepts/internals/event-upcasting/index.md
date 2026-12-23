# Event Upcasting Internals

Upcasting turns an old event into its current shape as it is read, so a stream written months ago still deserializes into today's classes. Protean upcasts events during deserialization, using the data structures, algorithms, and integration points described below.

For usage-level documentation, see the [Event Upcasting guide](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md).

## Architecture Overview

Upcasting works with two existing systems:

1. **The event store**: Stores raw event dicts with a versioned type string (e.g. `"MyDomain.OrderPlaced.v1"`)
1. **`Message.to_domain_object()`**: Deserializes a raw message into a typed domain event object

Upcasting intercepts the deserialization path when the stored type string doesn't match any registered event class. It transforms the raw payload through a chain of upcaster functions and resolves the correct (current) event class.

```
                ┌──────────────────────────────────────────────────┐
                │            Message.to_domain_object()            │
                │                                                  │
                │  1. Look up type_string in _events_and_commands  │
                │     ↓ found? → construct event (zero overhead)   │
                │     ↓ not found?                                 │
                │  2. Ask _upcaster_chain.resolve_event_class()    │
                │     ↓ not found? → raise DeserializationError    │
                │     ↓ found?                                     │
                │  3. Parse type_string → (base_type, from_version)│
                │  4. _upcaster_chain.upcast(base_type, version,   │
                │     data) → transformed data                     │
                │  5. Construct current event class with new data   │
                └──────────────────────────────────────────────────┘
```

**Key design property:** Current-version events take the fast path (step 1) with zero overhead. The upcaster chain is only consulted when the type string cache misses.

## Registration Model

### Upcasters register through the standard element lifecycle

Like every other element, a class statement on the `Upcaster` base routes through `_register_element`. As a result an upcaster:

- has a `UPCASTER` entry in the `DomainObjects` enum,
- is stored in the `_DomainRegistry` (the general element registry),
- appears in the IR elements index (so `protean ir show` lists it), and
- is validated by `domain.check()`, which reports a malformed registration as a structured error instead of crashing `protean check` with a traceback. A malformed registration is a duplicate, cyclic, or non-convergent chain, or an `event_type` string that names no registered event.

Upcasters remain **infrastructure helpers** for schema migration, so the lifecycle steps that only apply to business elements do nothing to them. `_register_element`'s association resolution no-ops on an upcaster (an upcaster has no fields), and the element-type-scoped `_prepare` steps (aggregate cluster assignment, fact-event generation) never enumerate upcasters.

Registration flow:

1. `domain.init()` registers each `Upcaster` class in the domain's folder. A class statement with `domain=` registers its class when Python creates it. Either path calls `_register_element(DomainObjects.UPCASTER, ...)`, which runs `upcaster_factory()` for validation and stores the class in the registry.
1. Later in `domain.init()`, `_build_upcaster_chains()` reads the registered upcasters from the registry and builds the chain. The build fails fast: a malformed chain raises `ConfigurationError`, and so does an `event_type` string that names no registered event.
1. `domain.check()` runs the same chain build under the collecting validator (`DomainValidator.validate_all()`), surfacing a malformed chain as an error (exit code 1) rather than raising.

### `Upcaster`

Defined in `src/protean/core/upcaster.py`, and exported from `protean` as `Upcaster`. Extends `Element` and `OptionsMixin` (the same base classes used by all Protean elements) for consistent meta-option handling.

The Upcaster reference lists each class keyword the `Upcaster` base accepts and the values it allows. `upcaster_factory()` checks those values when the upcaster registers.

**Abstract method:**

```
# fragment
@abstractmethod
def upcast(self, data: dict[str, Any]) -> dict[str, Any]:
    """Transform raw event data from from_version to to_version."""
```

The method receives the raw payload dict (as it was stored in the event store) and must return the transformed dict. It operates on **serialized data**, not typed event objects.

### The `Upcaster` Class Statement

A class statement on the `Upcaster` base takes the `event_type`, `from_version`, and `to_version` class keywords:

The event and aggregate this example uses

```
from protean import Aggregate, Domain, Event, Upcaster, apply
from protean.fields import Float, Identifier, String

domain = Domain(name="Ordering")


class OrderPlaced(Event, part_of="Order"):
    __version__ = 3
    order_id: Identifier(required=True)
    total_amount: Float(required=True)
    currency: String(required=True)


class Order(Aggregate, event_sourced=True):
    order_id: Identifier(identifier=True)
    total_amount: Float()
    currency: String()

    @apply
    def placed(self, event: OrderPlaced):
        self.order_id = event.order_id
        self.total_amount = event.total_amount
        self.currency = event.currency
```

```
class AddCurrency(Upcaster, event_type=OrderPlaced, from_version=1, to_version=2):
    def upcast(self, data):
        data["currency"] = "USD"
        return data


class RenameAmount(Upcaster, event_type=OrderPlaced, from_version=2, to_version=3):
    def upcast(self, data):
        data["total_amount"] = data.pop("amount")
        return data
```

`domain.init()` registers both classes, and runs `upcaster_factory()` on each for validation. Together the two upcasters above form the chain `v1 → v2 → v3`.

## Chain Building

### Data Structures

`UpcasterChain` (defined in `src/protean/utils/upcasting.py`) maintains three internal structures:

```
# fragment
class UpcasterChain:
    # Pre-build: edges collected during registration
    _edges: dict[str, list[tuple[int, int, type]]]
    # {event_base_type: [(from_version, to_version, upcaster_cls), ...]}

    # Post-build: pre-computed chains for O(1) lookup
    _chains: dict[tuple[str, int], list[Any]]
    # {(event_base_type, from_version): [upcaster_instance, ...]}

    # Post-build: old type strings → current event class
    _version_map: dict[str, type]
    # {"Domain.Event.v1": CurrentEventClass, ...}
```

### The `_build_upcaster_chains()` Method

Called during `domain.init()`, after `_prepare_elements()` has loaded the elements and, as its last step, `_set_and_record_event_and_command_type()` has populated `_events_and_commands`. Chain validation needs this type string registry to verify that terminal versions match registered event classes.

With validation on, `validate_unique_type_names()` runs first. Two events with the same name pool their upcasters into one chain, and the chain build would then report a misleading duplicate. Handlers are wired after the chains are built.

```
# fragment
# In Domain._prepare(), which Domain.init() calls:
self._prepare_elements(traverse)  # ends with _set_and_record_event_and_command_type()
if validate:
    self._type_manager.validate_unique_type_names()
    self._build_upcaster_chains()  # uses _events_and_commands
self._prepare_handlers()  # wires the handlers
```

The method:

1. Iterates `domain._upcasters`
1. Computes `event_base_type` from the event class name (or the `event_type` string): `"{domain.camel_case_name}.{event_name}"`. This matches the prefix of type strings (e.g. `"MyDomain.OrderPlaced"`)
1. Registers each edge in `UpcasterChain`
1. Calls `build_chains(events_and_commands)` to validate and pre-compute

### Chain Construction Algorithm

For each `event_base_type`, `build_chains()` performs:

**1. Build adjacency map**

```
adjacency = {from_version: (to_version, upcaster_cls)}
```

Each `from_version` maps to exactly one `(to_version, upcaster_cls)`. Duplicates (two upcasters with the same `from_version`) raise `ConfigurationError`.

**2. Find terminal version**

The terminal version is any version that appears as a `to_version` but never as a `from_version`. This must be exactly one version, if zero or multiple terminal versions exist, the chain is invalid.

```
# fragment
terminal_versions = all_to_versions - all_from_versions
assert len(terminal_versions) == 1  # or ConfigurationError
```

**3. Verify terminal matches registered event**

The terminal version must correspond to a registered event class. The expected type string is `"{event_base_type}.v{terminal_version}"` and must exist in `_events_and_commands`.

**4. Walk chains from each source version**

For each `from_version` that appears as a source, walk the adjacency map collecting upcaster instances until reaching the terminal:

```
# fragment
chain = []
v = start_version
while v in adjacency:
    if v in visited:
        raise ConfigurationError("Cycle detected")
    visited.add(v)
    to_v, upcaster_cls = adjacency[v]
    chain.append(upcaster_cls())  # instantiate once
    v = to_v

assert v == terminal_version  # or ConfigurationError
```

Upcasters are instantiated once during chain building and reused for every subsequent upcast call. Since `upcast()` should be stateless and side-effect- free, this is safe and avoids per-event instantiation overhead.

**5. Store results**

```
# fragment
self._chains[(event_base_type, start_version)] = chain
self._version_map[f"{event_base_type}.v{start_version}"] = current_cls
```

After building, `_edges` is cleared. It is no longer needed.

### Validation Errors

All validation runs at startup during `domain.init()`. No validation happens at runtime during deserialization. The following errors are caught:

| Error                | Cause                                                | Example                                           |
| -------------------- | ---------------------------------------------------- | ------------------------------------------------- |
| Duplicate upcaster   | Two upcasters with same `(event_type, from_version)` | Two classes both claiming `1→2`                   |
| Non-convergent chain | Multiple terminal versions                           | `1→2` and `3→4`, terminals are `2` and `4`        |
| Cycle                | Version graph contains a loop                        | `1→2` and `2→1`                                   |
| Missing event class  | Terminal version not in `_events_and_commands`       | Chain ends at `99` but event `__version__` is `2` |

A version gap passes `domain.init()`. The chain build walks only from versions that have an upcaster. An event at version `3` with a single `1→3` upcaster therefore builds, although version `2` has no path. `build_chains()` cannot tell whether a payload at version `2` was ever stored. `protean check` reports the gap as an `UPCASTER_GAP` warning. See [Version gaps](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/#version-gaps-protean-check).

## Runtime Execution

### The `to_domain_object()` Integration

The integration lives in `Message.to_domain_object()` in `src/protean/utils/eventing.py`. The upcasting part is short:

```
# fragment
def to_domain_object(self):
    type_string = self.metadata.headers.type
    element_cls = current_domain._events_and_commands.get(type_string)
    data = self.data

    if element_cls is None:
        # Type string not found — try upcasting
        upcaster_chain = current_domain._upcaster_chain
        element_cls = upcaster_chain.resolve_event_class(type_string)

        if element_cls is None:
            raise ConfigurationError(
                f"Message type {type_string} is not registered with the domain."
            )

        base_type, _, version_str = type_string.rpartition(".")
        from_version = int(version_str.lstrip("v"))
        data = upcaster_chain.upcast(base_type, from_version, data)

    return element_cls(_metadata=self.metadata, **data)
```

The real method also maps renamed field names and, in lenient mode, drops fields the class no longer has. It re-raises any failure, including the `ConfigurationError` above, as a `DeserializationError`.

### Type String Parsing

Type strings follow the format `"{DomainName}.{EventName}.{version}"`. The `rpartition(".")` call splits on the **last** dot:

- `"MyDomain.OrderPlaced.v1"` → `base_type="MyDomain.OrderPlaced"`, `from_version=1` (the `v` prefix is stripped and the rest parsed as an int)

Splitting on the last dot parses an event name that contains dots correctly, though Protean event names conventionally contain none.

### Chain Application

`UpcasterChain.upcast()` is a simple loop:

```
# fragment
def upcast(self, event_base_type, from_version, data):
    chain = self._chains.get((event_base_type, from_version))
    if not chain:
        return data
    for upcaster in chain:
        data = upcaster.upcast(data)
    return data
```

Each upcaster receives the output of the previous one. The chain was pre-computed during `build_chains()`, so lookup is O(1) and application is O(n) where n is the number of version hops (typically 1-3).

### Metadata Handling

After upcasting, the event is constructed with the **original metadata**:

```
# fragment
return element_cls(_metadata=self.metadata, **data)
```

This means `metadata.headers.type` still contains the old type string (e.g. `"Domain.OrderPlaced.v1"`) even though the constructed event is the current version. That header tells you which version was actually stored.

`metadata.domain.version` is different. `Event.__init__` rebuilds the domain metadata and sets `version` from the event class. On the constructed event, `metadata.domain.version` therefore reads the current version (`3` for a `v1` message upcast to `v3`). The stored version stays on the `Message` that was read (`message.metadata.domain.version`).

## All Deserialization Paths

Upcasting works transparently in all paths that flow through `Message.to_domain_object()`:

| Path                               | How it reaches `to_domain_object()`                                                                                        |
| ---------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| **Aggregate reconstruction**       | `domain.event_store.load_aggregate()` → reads events from store → `Message.to_domain_object()` → `aggregate._apply(event)` |
| **Repository.get()**               | Delegates to event store → same as above                                                                                   |
| **Event handler dispatch**         | `EventStoreSubscription` reads events → `Message.to_domain_object()` → `handler.handle(event)`                             |
| **Projector dispatch**             | Same path as event handlers                                                                                                |
| **Manual `Message.deserialize()`** | User code calls `msg.to_domain_object()` directly                                                                          |

Because all these paths converge on `to_domain_object()`, upcasting is automatic in all of them. No path needs special handling.

## Performance Characteristics

### Current-Version Events (Hot Path)

```
_events_and_commands.get(type_string) → hit → construct event
```

A single dict lookup. Zero overhead from the upcasting system.

### Old-Version Events (Upcast Path)

```
_events_and_commands.get(type_string) → miss
→ _version_map.get(type_string) → hit → resolve class
→ type_string.rpartition(".") → parse
→ _chains.get((base_type, version)) → get chain
→ loop: upcaster.upcast(data) for each step
→ construct event
```

Two dict lookups + one string split + N upcaster calls. Since upcaster instances are pre-allocated and chains are pre-computed, the only variable cost is the upcaster logic itself (which should be fast dict operations).

### Memory

- One `UpcasterChain` instance per domain (attached to `domain._upcaster_chain`)
- One upcaster instance per registered step (created during `build_chains()`)
- Two dicts (`_chains` and `_version_map`) with entries proportional to the number of old versions across all event types
- `_edges` is cleared after building, releasing temporary registration data

## Relationship to Other Systems

### `_events_and_commands` Registry

The type string → class registry (`domain._events_and_commands`) is populated by `_set_and_record_event_and_command_type()` during `domain.init()`. It only contains **current-version** type strings (e.g. `"Domain.OrderPlaced.v3"`).

The upcaster chain's `_version_map` complements this by mapping **old-version** type strings (e.g. `"Domain.OrderPlaced.v1"`, `"Domain.OrderPlaced.v2"`) to the same current event class.

Together, they cover all possible type strings that might appear in the event store.

### Event Store Adapters

Upcasting is **adapter-agnostic**. It operates on the `Message` layer, which is common to all event store adapters (Memory, MessageDB, etc.). Event store adapters read raw messages and return `Message` objects. Upcasting happens when `to_domain_object()` is called on those messages.

### Snapshots

Snapshot-based aggregate loading (`part_of(**snapshot_data)`) bypasses `Message.to_domain_object()` and constructs the aggregate directly, so upcasting does **not** apply to snapshots. A snapshot taken under an old schema constructs only when the current class still accepts its payload. When a renamed, removed, or newly required field makes construction raise, Protean discards the stale snapshot, rebuilds the aggregate by replaying the event stream (where upcasting does apply), and logs a warning on the `protean.snapshot` channel. On a stream that [`protean eventstore prune`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore/#protean-eventstore-prune) has trimmed, the replay raises `ObjectNotFoundError` instead. See [Snapshots and schema changes](https://docs.proteanhq.com/dev/guides/change-state/snapshots/#snapshots-and-schema-changes) and the [schema-evolution ladder](https://docs.proteanhq.com/dev/adr/0040-schema-evolution-ladder/index.md).

### `domain.init()` Ordering

The call order during initialization matters:

```
domain.init()
  → _set_and_record_event_and_command_type()  # 1. Build type string registry
  → _build_upcaster_chains()                  # 2. Validate & build chains
  → _setup_command_handlers()                 # 3. (unrelated)
  → ...
```

Step 2 depends on step 1 because chain validation verifies that terminal versions have matching entries in `_events_and_commands`.

## Testing Approach

The upcasting system is tested at four levels:

1. **Unit: Registration** (`tests/upcaster/test_upcaster_registration.py`), `upcaster_factory` validation, meta options, error cases
1. **Unit: Chain building** (`tests/upcaster/test_upcaster_chain.py`), `UpcasterChain` construction, validation errors, chain resolution
1. **Integration: Deserialization** (`tests/upcaster/test_upcaster_deserialization.py`), `Message.to_domain_object()` with old-version messages, round-trip through event store
1. **Integration: Event sourcing** (`tests/upcaster/test_upcaster_event_sourcing.py`), Full aggregate reconstruction with mixed-version events, repository access

Tests write raw events directly to the event store (bypassing normal event creation) to simulate historical events with old schemas. This accurately reproduces the real-world scenario of an event store containing events from different eras of the application.
