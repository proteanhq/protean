"""A domain with a structural error: a misconfigured identity strategy.

CLI tests use it for the error exit code and the error display in rich output.
"""

from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="TEST26")
domain.config["identity_strategy"] = "function"


class Order(Aggregate):
    name = String(max_length=100)
