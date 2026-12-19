"""A class that uses a shared type declared after it, under ``from __future__ import annotations``."""

from __future__ import annotations

from typing import Annotated

from protean import Aggregate
from protean.fields import field


class LateContact(Aggregate):
    email: LateEmail


type LateEmail = Annotated[str, field(max_length=8)]
