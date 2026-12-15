"""Fixture: typed query dispatch resolves the declared result type.

A query declares the type its handler returns by subscripting the base:
``Query[OrderSummary]``. ``domain.dispatch`` then resolves to that type at
the call site. A bare ``Query`` subclass keeps resolving to ``Any``.

Instances are built with ``cast`` on purpose: the point under test is how
``dispatch`` types its result from the query's *static* type, not how the
element synthesizes ``__init__``. ``cast`` keeps the fixture free of
call-arg noise that differs between mypy and pyright.
"""

from typing import cast

from protean import Projection, Query
from protean.domain import Domain
from protean.fields import Identifier, String

domain = Domain(__file__, "TestDomain")


class OrderSummary(Projection, domain=domain):
    order_id = Identifier(identifier=True)
    status = String(max_length=20)


class GetOrderSummary(Query[OrderSummary], part_of=OrderSummary, domain=domain):
    order_id = Identifier(required=True)


class GetAnything(Query, part_of=OrderSummary, domain=domain):
    order_id = Identifier(required=True)


typed_query = cast(GetOrderSummary, ...)
untyped_query = cast(GetAnything, ...)

# A typed query resolves to its declared result type.
reveal_type(domain.dispatch(typed_query))

# A bare (untyped) query keeps resolving to Any.
reveal_type(domain.dispatch(untyped_query))
