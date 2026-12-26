"""Elements that inherit a field from a class in another module."""

from protean import Aggregate
from protean.fields import String
from tests.ir.support.plain_alias_domain.reported import LocalOrder

# The inherited annotation names the alias of the module that declares the field.
type LocalId = str


class InheritingOrder(LocalOrder):
    remark: str


class DefaultedOrder(LocalOrder):
    remark: str
    local_id = "unknown"


class ReplacedOrder(LocalOrder):
    local_id = String(max_length=10)


class ReplacedOrderChild(ReplacedOrder):
    remark: str


class SameClassOrder(Aggregate):
    local_id: LocalId
