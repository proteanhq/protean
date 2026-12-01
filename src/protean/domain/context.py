"""Bind a domain to the current execution context."""

import logging
import sys
from collections.abc import Iterator
from types import TracebackType
from typing import TYPE_CHECKING, Any, Protocol, Self, cast

from typing_extensions import override

from protean.utils.globals import _domain_context_stack

if TYPE_CHECKING:
    from protean.domain import Domain


class _DomainContextStack(Protocol):
    """Typed view of the context stack methods this module calls.

    It types the call sites here without exposing the ``contextvars``-backed
    stack class from ``protean.utils.globals``.
    """

    @property
    def top(self) -> "DomainContext | None": ...

    def push(self, obj: "DomainContext") -> None: ...

    def pop(self) -> "DomainContext | None": ...


_domain_ctx_stack = cast(_DomainContextStack, _domain_context_stack)

# Tells an omitted ``default`` apart from an explicit None.
_sentinel: Any = object()

logger = logging.getLogger(__name__)


class _DomainContextGlobals:
    """Namespace that holds data for the duration of one domain context.

    Each domain context creates one, and the :data:`g` proxy exposes it.
    """

    def get(self, name: str, default: Any = None) -> Any:
        """Return an attribute, or ``default`` when it is absent."""
        return self.__dict__.get(name, default)

    def pop(self, name: str, default: Any = _sentinel) -> Any:
        """Remove and return an attribute, like :meth:`dict.pop`.

        Args:
            name: The attribute to remove.
            default: Value to return when the attribute is absent. Without it, an
                absent attribute raises ``KeyError``.
        """
        if default is _sentinel:
            return self.__dict__.pop(name)
        else:
            return self.__dict__.pop(name, default)

    def setdefault(self, name: str, default: Any = None) -> Any:
        """Return an attribute, and set it to ``default`` first when it is absent."""
        return self.__dict__.setdefault(name, default)

    def __contains__(self, item: str) -> bool:
        return item in self.__dict__

    def __iter__(self) -> Iterator[str]:
        return iter(self.__dict__)

    @override
    def __repr__(self) -> str:
        top = _domain_ctx_stack.top
        if top is not None:
            return f"<protean.g of {top.domain.name!r}>"
        return object.__repr__(self)


def has_domain_context() -> bool:
    """Return whether a domain context is active in the current execution context.

    This check never warns. ``bool(current_domain)`` gives the same answer, but
    it emits the "Working outside of domain context" warning when no context is
    active.
    """
    return _domain_ctx_stack.top is not None


class DomainContext:
    """Bind a domain to the current execution context.

    The backing stack uses stdlib ``contextvars``, so the active domain follows
    the execution context across OS threads, asyncio tasks, and ``await``
    boundaries.

    Args:
        domain: The domain to bind.
        **kwargs: Values set as attributes on the context's ``g`` namespace.
    """

    def __init__(self, domain: "Domain", **kwargs: Any) -> None:
        self.domain = domain
        self.g: _DomainContextGlobals = domain.domain_context_globals_class()

        for kw in kwargs.items():
            setattr(self.g, *kw)

        # Counts pushes, so a context pushed twice tears down only on its last pop.
        self._ref_count = 0

    @override
    def __repr__(self) -> str:
        return f"Domain Context (id={id(self)}, domain={self.domain.name})"

    def push(self) -> None:
        """Make this context the active domain context."""
        self._ref_count += 1
        _domain_ctx_stack.push(self)

    def pop(self, exc: Any = _sentinel) -> None:
        """Remove this context from the stack.

        The last pop of a context runs the domain's teardown functions with
        ``exc``, or with the exception being handled when ``exc`` is omitted.
        """
        try:
            self._ref_count -= 1
            if self._ref_count <= 0:
                if exc is _sentinel:
                    exc = sys.exc_info()[1]
                self.domain.do_teardown_domain_context(exc)
        finally:
            rv = _domain_ctx_stack.pop()
        assert rv is self, f"Popped wrong domain context.  ({rv!r} instead of {self!r})"

    def __enter__(self) -> Self:
        self.push()

        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.pop(exc_value)

        if exc_type is not None:
            raise cast(BaseException, exc_value).with_traceback(tb)
