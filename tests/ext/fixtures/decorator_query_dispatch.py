"""Fixture: a decorator-only query dispatches and resolves to ``Any``.

The signature of ``@domain.query`` types its result as the class it was
handed. Without the Protean mypy plugin, a checker sees a plain class. With
the plugin, mypy adds ``BaseQuery`` with no type argument. ``dispatch``
resolves to ``Any`` in both cases. The query carries no fields because mypy
and pyright disagree about how an unannotated field specifier reads on a plain
class, which has nothing to do with how ``dispatch`` types its result.
"""

from typing import cast

from protean import Projection
from protean.domain import Domain
from protean.fields import auto, field

domain = Domain(__file__, "TestDomain")


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    status: str | None = field(max_length=20, default=None)


@domain.query(part_of=OrderSummary)
class ListOrderSummaries:
    """A query with no filters."""


decorator_only_query = cast(ListOrderSummaries, ...)

reveal_type(domain.dispatch(decorator_only_query))
