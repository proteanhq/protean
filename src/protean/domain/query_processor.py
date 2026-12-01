"""Dispatch queries to their handlers and return the results synchronously."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from protean.core.query import BaseQuery
from protean.exceptions import IncorrectUsageError
from protean.utils import DomainObjects, fqn

if TYPE_CHECKING:
    from protean.core.query_handler import BaseQueryHandler
    from protean.domain import Domain

logger = logging.getLogger(__name__)


class QueryProcessor:
    """Dispatch queries to their registered handlers.

    ``Domain.__init__()`` creates one, and ``Domain.dispatch()`` calls it.

    Args:
        domain: The domain whose query handlers it looks up.
    """

    def __init__(self, domain: Domain) -> None:
        self._domain = domain

    def dispatch(self, query: Any) -> Any:
        """Run a query's handler synchronously and return its result.

        Dispatch starts no ``UnitOfWork``.

        Args:
            query: An instance of a ``@domain.query`` class.

        Raises:
            IncorrectUsageError: *query* is not a query, is not registered, or
                has no registered handler.
        """
        if not isinstance(query, BaseQuery):
            raise IncorrectUsageError(f"`{query.__class__.__name__}` is not a Query")

        if (
            fqn(query.__class__)
            not in self._domain.registry._elements[DomainObjects.QUERY.value]
        ):
            raise IncorrectUsageError(
                f"Query `{query.__class__.__name__}` is not registered "
                f"in domain {self._domain.name}"
            )

        handler_cls = self.handler_for(query)
        if handler_cls is None:
            raise IncorrectUsageError(
                f"No Query Handler registered for `{query.__class__.__name__}`"
            )

        tracer = self._domain.tracer
        with tracer.start_as_current_span("protean.query.dispatch") as span:
            span.set_attribute("protean.query.type", query.__class__.__type__)
            span.set_attribute("protean.handler.name", handler_cls.__name__)
            return handler_cls._handle(query)

    def handler_for(self, query: Any) -> type[BaseQueryHandler] | None:
        """Return the query handler class registered for *query*, or None."""
        for record in self._domain.registry._elements[
            DomainObjects.QUERY_HANDLER.value
        ].values():
            handler_cls: type[BaseQueryHandler] = record.cls
            # `_handlers` is a defaultdict, so a past lookup can leave an
            # empty set under a query the class does not read.
            if handler_cls._handlers.get(query.__class__.__type__):
                return handler_cls
        return None
