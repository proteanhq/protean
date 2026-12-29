# ruff: noqa: F401
from typing import Any

from app.domain import shop


@shop.aggregate
class Order:
    pass
