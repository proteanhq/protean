"""Classes that use shared types under ``from __future__ import annotations``."""

from __future__ import annotations

from typing import Annotated

from protean import Aggregate
from protean.fields import field

type Email = Annotated[str, field(max_length=254)]


class Contact(Aggregate):
    email: Email
    backup: Email | None = None
    tags: list[Email] = field(default_factory=list)
