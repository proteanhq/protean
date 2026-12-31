# Repository

Base class for repositories, the persistence abstraction for aggregates.
Repositories provide a collection-oriented interface (`add`, `get`, `all`) to
load and persist aggregates. The interface hides database details from the
domain code.

See [Repositories guide](../../guides/change-state/repositories.md) for practical
usage and [Repositories concept](../../concepts/building-blocks/repositories.md)
for design rationale.

::: protean.Repository
    options:
      show_root_heading: false
      inherited_members: false

## EventSourcedRepository {#eventsourcedrepository}

Base class for the repositories of event-sourced aggregates. It loads an aggregate
from its event stream, at the latest version or at a past one. The
[Temporal Queries guide](../../guides/change-state/temporal-queries.md) shows how to
load a past state.

::: protean.EventSourcedRepository
    options:
      show_root_heading: false
      inherited_members: false
