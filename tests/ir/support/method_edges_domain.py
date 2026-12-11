"""Domain module for the ``method_edges`` step of the IR builder.

The builder reads method bodies through the behavioral view to derive two kinds
of behavioral edge. The elements therefore need a module on disk. The builder
parses this source and runs none of it.

For aggregates and entities, the builder derives ``raises``. It records every
event constructed in a method with a ``raise_`` call. It matches the called
method name, so a ``user.raise_(...)`` call in a factory method counts. It
over-reports: when a method builds two events and raises one, both are recorded.

For command handlers, event handlers, projectors and process managers, the
builder derives ``invokes``. It records a call whose method name matches exactly
one method of the elements in scope. It skips a name that two elements share.

``Order`` and its cluster carry the ``raises`` cases. The handlers, the process
manager and the projector each call ``Order.place`` to test their own scope
lookup.
"""

from protean import handle
from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.entity import BaseEntity
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.process_manager import BaseProcessManager
from protean.core.projection import BaseProjection
from protean.core.projector import BaseProjector
from protean.core.value_object import BaseValueObject
from protean.fields import Identifier, String


class OrderPlaced(BaseEvent):
    order_id = Identifier()


class OrderCancelled(BaseEvent):
    order_id = Identifier()


class OrderShipped(BaseEvent):
    order_id = Identifier()


class OrderDelivered(BaseEvent):
    order_id = Identifier()


class OrderRegistered(BaseEvent):
    order_id = Identifier()


class LineAdjusted(BaseEvent):
    order_id = Identifier()


class OrderTag(BaseValueObject):
    label = String(max_length=20)


class Order(BaseAggregate):
    name = String(max_length=50)

    def place(self):
        # The base case: ``self.raise_`` of a newly constructed event.
        event = OrderPlaced(order_id=self.id)
        self.raise_(event)

    def annotate(self):
        # The value object built beside the raise records no edge.
        tag = OrderTag(label="priority")
        self.raise_(OrderCancelled(order_id=self.id))
        return tag

    def split(self):
        # The method builds two events and raises one, and both are recorded.
        # This case pins the documented over-report.
        shipped = OrderShipped(order_id=self.id)
        delivered = OrderDelivered(order_id=self.id)
        self.raise_(shipped)
        return delivered

    def preview(self):
        # With no ``raise_`` call, the constructed event records no edge.
        return OrderPlaced(order_id=self.id)

    @classmethod
    def register_new(cls, name):
        # The factory idiom raises through a local, so the receiver role is
        # UNKNOWN. The edge still counts.
        order = cls(name=name)
        order.raise_(OrderRegistered(order_id=order.id))
        return order

    def escalate(self, event):
        # The method re-raises an event it receives and constructs none, so no
        # edge is recorded.
        self.raise_(event)

    def touch(self):
        # ``OrderLine.touch`` has the same name.
        return self.name


class OrderLine(BaseEntity):
    label = String(max_length=50)

    def adjust(self):
        # An entity raise shows that the derivation covers entities too.
        self.raise_(LineAdjusted(order_id=self.id))

    def touch(self):
        return self.label


class PlaceOrder(BaseCommand):
    order_id = Identifier()
    name = String()


class TouchOrder(BaseCommand):
    order_id = Identifier()


class OrderCommandHandler(BaseCommandHandler):
    @handle(PlaceOrder)
    def handle_place(self, command):
        # ``place`` matches one cluster method, ``Order.place``, so the edge is
        # recorded.
        order = Order(name=command.name)
        order.place()

    @handle(TouchOrder)
    def handle_touch(self, command):
        # ``touch`` matches ``Order.touch`` and ``OrderLine.touch``, so the
        # builder skips it. This method then has no ``method_edges`` entry.
        order = Order(name="x")
        order.touch()
        # The builder finds no trailing name in a computed callee, so it adds no
        # edge.
        # It is in this method so that ``handle_touch`` stays without edges.
        {"place": order.place}[command.order_id]()


class OrderNotifier(BaseEventHandler):
    @handle(OrderPlaced)
    def on_placed(self, event):
        # An event handler finds its scope through its own ``part_of`` cluster,
        # the same as a command handler.
        order = Order(name="notify")
        order.place()

    @handle(OrderCancelled)
    def on_cancelled(self, event):
        # Only the ``OrderLine`` entity defines ``adjust``, so this invoke edge
        # names the entity.
        line = OrderLine(label="revised")
        line.adjust()


class OrderProcess(BaseProcessManager):
    order_id = Identifier()
    status = String(default="new")

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_placed(self, event):
        # A process manager has no ``part_of`` cluster. Its scope is the union
        # of the clusters of the messages it handles, here the ``Order`` cluster.
        self.order_id = event.order_id
        order = Order(name="pm")
        order.place()


class OrderView(BaseProjection):
    order_id = Identifier(identifier=True)
    name = String()


class OrderViewProjector(BaseProjector):
    @handle(OrderPlaced)
    def project_placed(self, event):
        # As for a process manager, a projector's scope is the union of the
        # clusters of the events it handles.
        order = Order(name="proj")
        order.place()


class Catalog(BaseAggregate):
    """Control case: its one method neither raises nor invokes, so it has no ``method_edges`` key."""

    title = String(max_length=50)

    def rebuild(self):
        return self.title
