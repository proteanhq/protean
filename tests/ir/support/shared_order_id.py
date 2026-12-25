"""A second module with a shared type named ``OrderId``, and a longer ``max_length``."""

from typing import Annotated

from protean.fields import field

type OrderId = Annotated[str, field(max_length=12)]
