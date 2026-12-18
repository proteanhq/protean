"""Fixture: a function the user names ``field`` keeps an ``init=False`` keyword.

Protean's ``field()`` is not imported here.
"""

from typing import Any

from protean import Domain

domain = Domain()


def field(**kwargs: Any) -> Any: ...


@domain.aggregate
class Plain:
    note: str = field(init=False)


Plain(note="a")  # module function keeps
