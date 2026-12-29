"""A domain with a structural error and ``[lint].level = "error"``.

``level = "error"`` turns off warning gating. A structural error still exits
1. The error is a misconfigured identity strategy, as in
``tests/support/domains/test26``. This domain also sets the level, so the test
covers both settings together.
"""

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="TEST35")
domain.config["identity_strategy"] = "function"
domain.config["lint"] = {"level": "error"}


class Order(Aggregate):
    name: str | None = field(max_length=100, default=None)
