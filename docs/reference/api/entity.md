# Entity

Base class for entities, domain objects with unique identity that live within
an aggregate. Entities are always accessed through their parent aggregate and
cannot exist independently.

See [Entities guide](../../guides/domain-definition/entities.md) for practical
usage and [Entities concept](../../concepts/building-blocks/entities.md) for
design rationale.

::: protean.Entity
    options:
      show_root_heading: false
      inherited_members: false

## invariant

`@invariant.pre` and `@invariant.post` mark methods of an aggregate, an entity, a
value object or a domain service. See
[Invariants](../../guides/domain-behavior/invariants.md) for usage.

::: protean.invariant
    options:
      show_root_heading: false
