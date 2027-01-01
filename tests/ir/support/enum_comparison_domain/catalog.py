"""Method bodies for the ENUM_COMPARED_WITH_RAW_VALUE tests.

Each method of ``Order`` holds one comparison, and a test finds the finding for
a method by the method name in its message. ``SpecialOrder``, ``LineItem`` and
``Address`` each hold one comparison that gives a finding. The other elements
hold the cases that give no finding.
"""

import datetime
from enum import Enum, IntEnum, IntFlag, StrEnum

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Entity,
    Repository,
    ValueObject,
    handle,
)
from protean.fields import FieldSpec, auto, field
from protean.utils.globals import current_domain
from tests.ir.support.enum_comparison_domain import config


class OrderStatus(Enum):
    DRAFT = "draft"
    PLACED = "placed"
    SHIPPED = "shipped"


class Priority(Enum):
    LOW = 1
    HIGH = 2
    UNSET = -1


class Stamp(Enum):
    EPOCH = datetime.date(1970, 1, 1)


class Shelving:
    class Shelf(Enum):
        TOP = "top"


class Channel(StrEnum):
    WEB = "web"
    STORE = "store"


class Size(IntEnum):
    SMALL = 1
    LARGE = 2


class Access(IntFlag):
    NONE = 0
    READ = 1
    WRITE = 2
    ALL = 3
    EMPTY = 0


class Order(Aggregate):
    order_id: str = auto(identifier=True)
    status: OrderStatus
    previous_status: OrderStatus | None = None
    priority: Priority
    channel: Channel
    size: Size
    access: Access
    shelf: Shelving.Shelf
    note: str | None = field(max_length=50, default=None)
    quantity: int | None = None

    @property
    def label(self) -> str:
        return "x"

    def eq_text(self):
        return self.status == "shipped"

    def ne_member_value(self):
        return self.status != OrderStatus.SHIPPED.value

    def reversed_operands(self):
        return "shipped" == self.status  # noqa: SIM300 - the case under test

    def in_tuple(self):
        return self.status in ("shipped", "placed")

    def not_in_list(self):
        return self.status not in ["draft"]

    def in_set_mixed(self):
        return self.status in {"shipped", "lost"}

    def optional_field(self):
        return self.previous_status == "shipped"

    def unheld_text(self):
        return self.status == "lost"

    def eq_member_value(self):
        return self.status == OrderStatus.SHIPPED.value

    def str_enum(self):
        return self.channel == "web"

    def int_enum_in(self):
        return self.size in (1, 2)

    def int_held(self):
        return self.priority == 2

    def int_unheld(self):
        return self.priority == 7

    def int_reversed(self):
        return 2 == self.priority  # noqa: SIM300 - the case under test

    def text_on_int_enum(self):
        return self.priority == "2"

    def int_negative(self):
        return self.priority == -1

    def in_member_and_text(self):
        return self.status in (OrderStatus.DRAFT, "shipped")

    def in_text_and_name(self):
        return self.status in ("shipped", self.note)

    def in_repeated_text(self):
        return self.status in ("shipped", OrderStatus.SHIPPED.value, "shipped")

    def nested_enum(self):
        return self.shelf == "top"

    def non_ascii_text(self):
        return self.status == "café"

    def flag_zero(self):
        return self.access == 0

    def flag_composite(self):
        return self.access == 3

    def flag_unheld(self):
        return self.access == 8

    def own_value(self):
        return self.status.value == "shipped"

    def str_field(self):
        return self.note == "shipped"

    def int_field(self):
        return self.quantity == 2

    def property_compared(self):
        return self.label == "x"

    def no_member_value(self):
        return self.status == config.Defaults.DEFAULT.value

    def value_through_an_instance(self):
        return self.status == config.Defaults.DEFAULT.EXTRA.value

    def value_from_a_module_not_imported(self):
        from unimported_statuses import OrderStatus

        return self.status == OrderStatus.SHIPPED.value

    def raising_metaclass(self):
        return self.status == config.Lazy.BROKEN.value

    def raising_module_getattr(self):
        return self.status == config.LAZY.MEMBER.value

    def date_member_value(self):
        return self.status == Stamp.EPOCH.value

    def container_on_the_left(self):
        return ("shipped",) in self.status

    def local_construction(self):
        order = Order(status=OrderStatus.DRAFT)
        return order.status == "draft"

    def member_compared(self):
        return self.status == OrderStatus.SHIPPED

    def enum_name_is_a_parameter(self, OrderStatus):
        return self.status == OrderStatus.SHIPPED.value

    def enum_name_is_assigned(self, other):
        OrderStatus = other
        return self.status == OrderStatus.SHIPPED.value

    def self_is_a_comprehension_target(self, others):
        return [self.status == "shipped" for self in others]

    def self_is_assigned(self, other):
        self = other  # noqa: PLW0642 - the case under test
        return self.status == "shipped"

    @staticmethod
    def self_in_a_static_method(self):  # noqa: PLW0211 - the case under test
        return self.status == "shipped"

    @staticmethod
    def self_second_in_a_static_method(other, self):
        return self.status == "shipped"

    def self_is_a_later_parameter(this, self):
        return self.status == "shipped"

    @classmethod
    def self_in_a_class_method(self):
        return self.status == "shipped"

    def nested_function(self):
        def inner():
            return self.status == "shipped"

        return inner


class SpecialOrder(Order):
    def inherited_field(self):
        return self.status == "shipped"


class LineItem(Entity, part_of=Order):
    status: OrderStatus

    def entity_compared(self):
        return self.status == "shipped"


class Address(ValueObject):
    kind: OrderStatus

    def value_object_compared(self):
        return self.kind == "shipped"


class TextOrder(Aggregate):
    status = FieldSpec(str, field_kind="status", choices=OrderStatus)
    kind = FieldSpec(str, choices=OrderStatus)

    def status_field(self):
        return self.status == "shipped"

    def choices_field(self):
        return self.kind == "shipped"

    def generated_id(self):
        return self.id == "shipped"


class ShipOrder(Command, part_of=Order):
    order_id: str | None = None


class OrderCommandHandler(CommandHandler, part_of=Order):
    mode = "bulk"

    @handle(ShipOrder)
    def ship(self, command):
        order = current_domain.repository_for(Order).get(command.order_id)
        if order.status == "shipped":
            return None
        return self.mode == "bulk"


class OrderRepository(Repository, part_of=Order):
    mode = "bulk"

    def bulk(self):
        return self.mode == "bulk"


class SuppressedOrder(Aggregate, suppress_checks=["ENUM_COMPARED_WITH_RAW_VALUE"]):
    status: OrderStatus

    def eq_text(self):
        return self.status == "shipped"


class PlainOrder(Aggregate):
    status: OrderStatus
