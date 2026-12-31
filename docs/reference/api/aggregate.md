# Aggregate

Base class for aggregate root entities, the primary building block for modeling
domain concepts that enforce consistency rules and manage state changes.

See [Aggregates guide](../../guides/domain-definition/aggregates.md) for practical
usage and [Aggregates concept](../../concepts/building-blocks/aggregates.md) for
design rationale.

::: protean.Aggregate
    options:
      show_root_heading: false
      inherited_members: false

## atomic_change

See [Change several fields together](../../guides/domain-behavior/invariants.md#atomic-changes) for usage.
[`invariant`](entity.md#invariant) declares the checks that the block turns off.

::: protean.atomic_change
    options:
      show_root_heading: false
