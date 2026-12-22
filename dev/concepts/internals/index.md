# Internals

The design reasoning and internal architecture behind Protean's core systems. Read these if you are contributing, or if you want to know **why** Protean works the way it does rather than only how to use it.

These pages give more detail than the guides. The guides show you what to write, while the internals pages explain how Protean makes it work and the decisions that shaped it.

## Topics

- [Field system](https://docs.proteanhq.com/dev/concepts/internals/field-system/index.md): How Protean's field functions translate domain vocabulary into Pydantic's type system, and why three definition styles are supported.
- [Shadow fields](https://docs.proteanhq.com/dev/concepts/internals/shadow-fields/index.md): How ValueObject and Reference fields are flattened into database columns via shadow fields, and why shadow fields are not part of Pydantic's model fields.
- [Query system](https://docs.proteanhq.com/dev/concepts/internals/query-system/index.md): How the Repository → QuerySet → DAO service → adapter DAO chain works, Q object expression trees, lookup resolution, lazy evaluation, and entity state tracking.
- [Event sourcing](https://docs.proteanhq.com/dev/concepts/internals/event-sourcing/index.md): How `raise_()` invokes `@apply` handlers, aggregate reconstitution via `_create_for_reconstitution()` and `from_events()`, version tracking, invariant checking during replay, and causation chain traversal algorithms.
- [Event upcasting](https://docs.proteanhq.com/dev/concepts/internals/event-upcasting/index.md): How old event payloads are transparently transformed to the current schema during deserialization, chain building algorithm, validation, and integration with `Message.to_domain_object()`.
- [Intermediate Representation (IR)](https://docs.proteanhq.com/dev/concepts/internals/ir-specification/index.md): The portable JSON format that captures domain model topology, elements, their shape, and how they connect.
