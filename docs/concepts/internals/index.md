# Internals

The design reasoning and internal architecture behind Protean's core systems.
Read these if you are contributing, or if you want to know **why** Protean
works the way it does rather than only how to use it.

These pages give more detail than the guides. The guides show you what to
write, while the internals pages explain how Protean makes it work and the
decisions that shaped it.

## Topics

- [Field system](./field-system.md): How Protean's field functions translate
  domain vocabulary into Pydantic's type system, and why three definition
  styles are supported.
- [Shadow fields](./shadow-fields.md): How ValueObject and Reference fields map to
  flat database columns through shadow fields, and why shadow fields are not
  part of Pydantic's model fields.
- [QuerySet internals](./query-system.md): How the Repository → QuerySet → DAO service →
  adapter DAO chain works, Q object expression trees, lookup resolution, lazy
  evaluation, and entity state tracking.
- [Event sourcing](./event-sourcing.md): How `raise_()` invokes `@apply`
  handlers, aggregate reconstitution via `_create_for_reconstitution()` and
  `from_events()`, version tracking, invariant checking during replay, and
  causation chain traversal algorithms.
- [Event upcasting](./event-upcasting.md): How old event payloads are
  transparently transformed to the current schema during deserialization,
  chain building algorithm, validation, and integration with
  `Message.to_domain_object()`.
- [Intermediate Representation (IR)](./ir.md): What the IR records about a
  domain model, what it leaves out, and why. The
  [IR Specification](../../reference/ir-specification.md) lists every key.
