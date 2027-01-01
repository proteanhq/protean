# Read Models

Projections are read-optimized views. Projectors maintain them by reacting to
domain events. Together, projections and projectors form the read side of CQRS.

**Guides:**
[Projections](../../guides/consume-state/projections.md) ·
[Projectors](../../guides/consume-state/projectors.md)

---

::: protean.Projection
    options:
      inherited_members: false

---

::: protean.Projector
    options:
      inherited_members: false

---

::: protean.core.view.ReadView
    options:
      inherited_members: false

---

::: protean.core.queryset.ReadOnlyQuerySet
    options:
      inherited_members: false
