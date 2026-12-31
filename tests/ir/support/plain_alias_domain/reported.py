"""Elements whose fields use a plain alias.

The rule reports each such field, except the one on ``SuppressedOrder``.
"""

from protean import Aggregate, Command, Entity, Event, ValueObject
from protean.fields import FieldSpec
from tests.ir.support import plain_alias_domain as package
from tests.ir.support.plain_alias_domain import CustomerId as ReexportedId
from tests.ir.support.plain_alias_domain import types
from tests.ir.support.plain_alias_domain.sales.lines.types import LineId
from tests.ir.support.plain_alias_domain.types import (
    Codes,
    CustomerId,
    DerivedId,
    Items,
    MaybeCode,
    Payload,
    ProductId,
)
from tests.ir.support.plain_alias_domain.types import CustomerId as CID

LocalId = str


class Order(Aggregate):
    customer_id: CustomerId
    note: str


class ProductOrder(Aggregate):
    product_id: ProductId


class OptionalOrder(Aggregate):
    customer_id: CustomerId | None = None


class ListOrder(Aggregate):
    customer_ids: list[CustomerId]


class DictOrder(Aggregate):
    by_region: dict[str, CustomerId]


class ReexportedOrder(Aggregate):
    customer_id: ReexportedId


class DeepOrder(Aggregate):
    line_id: LineId


class DerivedOrder(Aggregate):
    derived_id: DerivedId


class PayloadOrder(Aggregate):
    payload: Payload


class CodesOrder(Aggregate):
    codes: Codes


class MaybeOrder(Aggregate):
    code: MaybeCode = None


class LocalOrder(Aggregate):
    local_id: LocalId


class QuotedOrder(Aggregate):
    customer_id: "CustomerId | None" = None


class RenamedOrder(Aggregate):
    customer_id: CID


class DottedOrder(Aggregate):
    customer_id: types.CustomerId


class PackageDottedOrder(Aggregate):
    customer_id: package.types.CustomerId


class TwoAliasOrder(Aggregate):
    document: Payload | Items


class FieldFunctionOrder(Aggregate):
    customer_id: CustomerId = FieldSpec(str, max_length=36)


class OrderLine(Entity, part_of=Order):
    product_id: ProductId


class Buyer(ValueObject):
    customer_id: CustomerId


class OrderPlaced(Event, part_of=Order):
    customer_id: CustomerId


class PlaceOrder(Command, part_of=Order):
    customer_id: CustomerId


class SuppressedOrder(Aggregate, suppress_checks=["PLAIN_ALIAS_FIELD_TYPE"]):
    customer_id: CustomerId
