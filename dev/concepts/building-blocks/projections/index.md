# Projections

A projection is a read-optimized, denormalized view of domain data. It belongs to the query side of a CQRS architecture. It is purpose-built to serve specific read use-cases efficiently, without the constraints or complexity of the domain model that produced the data.

Projections are populated by [projectors](https://docs.proteanhq.com/dev/concepts/building-blocks/projectors/index.md) in response to [domain events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/index.md). They are never written to directly by domain logic.

## Facts

### Projections are query-optimized data structures.

A projection is shaped for the needs of the reader, not the writer. It may flatten nested relationships, pre-compute derived values, or combine data from multiple [aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md) into a single queryable record. The goal is to make reads fast, simple, and free from joins or post-processing.

### Projections support simple field types and value objects.

Projections hold simple, scalar field types (strings, integers, floats, identifiers, timestamps). They may also embed [value objects](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/index.md) to group related attributes, such as an address or a monetary amount. The database stores a value object as one column per inner field (e.g. `billing_address_street`, `billing_address_city`), so a query can filter on one column.

Projections cannot contain entities or aggregates. These belong to the domain model, not the read side.

### Projections can be stored in a database or cache.

A projection can be persisted to a database provider for durable storage, or to a cache (such as Redis) for high-speed access. The choice depends on the read pattern. Caching suits high-throughput, low-latency lookups, while database storage suits complex queries and long-term retention.

### Every projection has exactly one identifier.

A projection has exactly one identifier field, so every projection record can be uniquely addressed for retrieval, updating, and deletion. A projection declares at most one identifier. When a projection declares none, Protean adds a field named `id` as its identifier, the same as on an aggregate. An abstract projection declared with the class keyword, as in `class Base(Projection, abstract=True):`, gets no added `id`.

### Projections are populated by projectors.

Projections do not decide how they are built; [projectors](https://docs.proteanhq.com/dev/concepts/building-blocks/projectors/index.md) do. Projectors listen to domain events and write or update projection records accordingly. The projection itself is a passive data structure.

### Projections enable read/write separation.

By decoupling the read model from the write model, projections allow each side to evolve independently. The write side can be normalized and optimized for business-rule enforcement, while the read side can be denormalized and optimized for query performance. Changes to one do not force changes on the other.

An aggregate is shaped for consistency. Loading a whole aggregate to show one row of a dashboard reads more data than the row needs. A projection stores that row in the shape the reader asks for.

### Projections have a dedicated read-only query API.

`domain.view_for(ProjectionClass)` returns a `ReadView`, which reads a projection and has no write methods. API endpoints and query handlers read projections through it, so a read cannot change the projection. The ReadView reference lists its methods.

### Projections have three read entry points.

| Entry point                         | Returns                                                                                                           | Use it for                                                    |
| ----------------------------------- | ----------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------- |
| `domain.dispatch(query)`            | What the [query handler](https://docs.proteanhq.com/dev/concepts/building-blocks/query-handlers/index.md) returns | A named query with checked parameters                         |
| `domain.view_for(Projection)`       | A `ReadView`                                                                                                      | A lookup, a filter or a page of records                       |
| `domain.connection_for(Projection)` | The client of the database or cache                                                                               | A query that `ReadView` cannot run, such as a SQL aggregation |

A projector writes a projection in a database through `domain.repository_for(Projection)`, and a projection in a cache through `domain.cache_for(Projection)`.

### Projections can aggregate data across aggregates.

A single projection can combine data from multiple aggregate streams. For example, an "Order Summary" projection might incorporate data from Order, Customer, and Inventory aggregates. A query for the same data against the write-side models would load each aggregate separately and combine them in code.

### Projections can be rebuilt from events.

[`protean projection rebuild`](https://docs.proteanhq.com/dev/reference/cli/data/projection/index.md) deletes a projection's data and replays the stored events through its projectors.

### Projection schemas are independent of aggregate schemas.

A projection's field structure does not need to mirror the aggregate that produced the data. Fields can be renamed, combined, filtered, or derived to suit the specific query use-case the projection serves.

______________________________________________________________________

## Next steps

For practical details on defining and using projections in Protean, see the guide:

- [Projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md): Define a projection, choose its storage, and query it.
- [Projectors](https://docs.proteanhq.com/dev/guides/consume-state/projectors/index.md): Define a projector, handle events with `@on`, and test it.

For design guidance:

- [Design Events for Consumers](https://docs.proteanhq.com/dev/patterns/design-events-for-consumers/index.md): Structuring events so projectors can build reliable read models.
