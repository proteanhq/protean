"""Pydantic models outside Protean with annotations that Python 3.14 evaluates on access.

Python 3.12 and 3.13 raise ``NameError`` when they import this module.
"""

from typing import Annotated

from pydantic import BaseModel, Field

type Early = int


class EarlyOutside(BaseModel):
    x: Annotated[Early, Field(gt=1)] = 2


class LateOutside(BaseModel):
    x: Late | None = None  # noqa: F821


type Late = int

LateOutside.model_rebuild()
