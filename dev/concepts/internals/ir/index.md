# Intermediate Representation (IR)

The Protean IR captures the **topology** of a domain model (what elements exist, what shape they have, and how they connect) in a portable JSON format. It is the machine-readable representation of everything a `Domain` knows after `domain.init()` completes.

The IR answers three kinds of questions:

- **Structural**: What aggregates exist? What entities, value objects, fields, and constraints do they contain?
- **Behavioral**: What commands target which aggregates? What events do they raise? What handlers process those commands and events?
- **Infrastructure**: What repositories persist which aggregates? What database models map them?

The IR leaves out **logic**: how a method computes its result, how invariants are evaluated, and what transformations handlers perform. From method bodies it records only connections, as [method edges](https://docs.proteanhq.com/dev/reference/ir-specification/#method-edges): the events an aggregate or entity method raises, and the element methods a handler calls.

______________________________________________________________________

## Philosophy & Principles

**Topology, not logic.** The IR captures *what* exists and *how it connects*. For an aggregate with a post-invariant named `order_must_have_items`, the IR records that the guard exists and when it runs. It leaves out what the guard checks, and records a hash of the guard's source so that `protean ir diff` shows an edit to it.

**Declare, don't detect.** Some information the IR needs cannot be found by introspection, such as whether an event is published. The developer declares that information explicitly through class keywords, and the IR does not detect it by static analysis of Python source.

**Aggregate-centric, flow-aware.** The primary organization mirrors DDD's aggregate cluster concept. The IR places cross-cutting concerns (domain services, process managers, subscribers) in a separate section.

**Deterministic and diffable.** The same domain model always produces byte-identical IR JSON, apart from the `generated_at` timestamp. `protean ir show --canonical` omits the timestamp. Git diffing, compatibility checking and staleness detection depend on this.

**One document, one bounded context.** A single IR document represents one `Domain` instance = one bounded context. Multiple aggregates within one bounded context are normal in DDD. For example, `Order` and `Payment` aggregates in the same domain are two clusters within one bounded context (BC).

**Lossless within scope.** Every piece of structural and behavioral metadata available on the composite root after `domain.init()` is capturable in the IR. Downstream tools never need to go back to Python source for information they need.

**Uniform over special-cased.** Every element carries an `element_type` discriminator. Handler wiring always uses lists (even for 1:1 cardinality). This makes generic IR processing possible without type-specific code paths.

**Open for extension.** Every object in the IR can carry additional keys in future versions. Consumers MUST ignore keys they don't recognize.

______________________________________________________________________

## Design Decisions

### What the IR Does Not Capture

- Method implementations and handler bodies, apart from their method edges
- Runtime state (aggregate instances, event store positions)
- Adapter internals (connection strings, query implementations)
- Python AST or source text. Invariants and validators carry a hash of their source
- Element inheritance (Protean elements are flat, matched by `__type__`)
- A complete list of aggregate and entity methods. `method_edges` names only the methods that the [extraction rules](https://docs.proteanhq.com/dev/reference/ir-specification/#method-edges) match
- Custom class keywords (framework uses a predefined set only)

### Key Trade-offs

**FQN refactoring fragility.** FQNs change when code is moved. Commands and events have the refactor-proof `__type__` string for behavioral identity. A future version may introduce `canonical_id` for structural elements.

**Subscriber thinness.** Subscribers capture only `broker` and `stream`. Visualization tools cannot draw data flow edges through subscribers because internal dispatching is logic. A future version may add `dispatches` declarations.

**Callable defaults.** Callables are not JSON-serializable. The sentinel `"<callable>"` indicates a default exists without revealing what it produces.

**Float serialization.** Python's `json.dumps()` is the reference serializer. `0.0` serializes as `0.0` (not `0`), preserving type distinction across Python 3.12+.

______________________________________________________________________

## Next steps

- [IR Specification](https://docs.proteanhq.com/dev/reference/ir-specification/index.md): Every key of the IR document, the compatibility contract, the determinism rules and the JSON Schema.
- [Inspecting the IR](https://docs.proteanhq.com/dev/guides/compose-a-domain/inspecting-the-ir/index.md): Generate and read the IR of your own domain.
