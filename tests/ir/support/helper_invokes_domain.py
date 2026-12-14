"""Domain module for ``invokes`` edges reached through a handler's helpers.

The builder follows a call from a handler method into a function defined at
the top level of this module, and into a private method of the handler class
called on ``self``. It follows each at any depth and reads each body once, so
recursion ends. It does not follow a helper imported from another module.

``Shipment`` holds uniquely named methods. ``Shipment.inspect`` and
``Parcel.inspect`` share a name, so a call to ``inspect`` is ambiguous. The
builder parses this source and runs none of it.
"""

from protean import handle
from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.entity import BaseEntity
from protean.core.event import BaseEvent
from protean.core.process_manager import BaseProcessManager
from protean.core.projection import BaseProjection
from protean.core.projector import BaseProjector
from protean.fields import Identifier, String
from tests.ir.support import helper_invokes_imported
from tests.ir.support.helper_invokes_imported import dispatch_shipment


class ShipmentCreated(BaseEvent):
    shipment_id = Identifier()


class Shipment(BaseAggregate):
    name = String(max_length=50)

    def cancel(self):
        return self.name

    def release(self):
        return self.name

    def reserve(self):
        return self.name

    def hold(self):
        return self.name

    def track(self):
        return self.name

    def archive(self):
        return self.name

    def dispatch(self):
        return self.name

    def refund(self):
        return self.name

    def audit(self):
        return self.name

    def inspect(self):
        # ``Parcel.inspect`` has the same name.
        return self.name


class Parcel(BaseEntity):
    label = String(max_length=50)

    def inspect(self):
        return self.label


class CancelShipment(BaseCommand):
    shipment_id = Identifier()


class ReserveShipment(BaseCommand):
    shipment_id = Identifier()


class HoldShipment(BaseCommand):
    shipment_id = Identifier()


class InspectShipment(BaseCommand):
    shipment_id = Identifier()


class ReleaseShipment(BaseCommand):
    shipment_id = Identifier()


class DispatchShipment(BaseCommand):
    shipment_id = Identifier()


class ProbeShipment(BaseCommand):
    shipment_id = Identifier()


class ShadowByParameter(BaseCommand):
    shipment_id = Identifier()


class ShadowByAssignment(BaseCommand):
    shipment_id = Identifier()


class ShadowByNestedDef(BaseCommand):
    shipment_id = Identifier()


class ShadowInHelper(BaseCommand):
    shipment_id = Identifier()


class ShadowByGlobal(BaseCommand):
    shipment_id = Identifier()


def cancel_shipment(shipment):
    shipment.cancel()


def reserve_outer(shipment):
    reserve_inner(shipment)


def reserve_inner(shipment):
    shipment.reserve()


def hold_until_done(shipment, depth):
    # The function calls itself, so the walk must stop.
    if depth:
        hold_until_done(shipment, depth - 1)
    shipment.hold()


def track_ping(shipment):
    track_pong(shipment)
    shipment.track()


def track_pong(shipment):
    # ``track_ping`` and ``track_pong`` call each other.
    track_ping(shipment)


def inspect_shipment(shipment):
    shipment.inspect()


def archive_async_helper(shipment):
    shipment.archive()


async def audit_async(shipment):
    shipment.audit()


def refund_unused(shipment):
    shipment.refund()


def Refunder(shipment):
    # A later class of the same name rebinds the module name, so a call to
    # ``Refunder`` resolves to the class and the builder does not follow it.
    shipment.refund()


class Refunder:  # noqa: F811
    def __init__(self, shipment):
        shipment.refund()


def refund_reassigned(shipment):
    # A later assignment rebinds the name, so the builder does not follow it.
    shipment.refund()


refund_reassigned = refund_unused  # noqa: F811


def refund_reimported(shipment):
    # A later import rebinds the name, so the builder does not follow it.
    shipment.refund()


from tests.ir.support.helper_invokes_imported import (
    dispatch_by_module as refund_reimported,  # noqa: F811
)


def track_through(shipment, track_ping):
    # The parameter shadows the module's ``track_ping``.
    track_ping(shipment)


class ShipmentCommandHandler(BaseCommandHandler):
    @handle(CancelShipment)
    def handle_cancel(self, command):
        shipment = Shipment(name="x")
        cancel_shipment(shipment)
        # A two-level chain reaches ``Shipment.reserve``.
        reserve_outer(shipment)

    @handle(HoldShipment)
    def handle_hold(self, command):
        shipment = Shipment(name="x")
        hold_until_done(shipment, 3)
        track_ping(shipment)
        self._loop_back(shipment)

    def _loop_back(self, shipment):
        # The private methods call themselves and each other, so the walk must
        # stop.
        self._loop_back(shipment)
        self._loop_again(shipment)

    def _loop_again(self, shipment):
        self._loop_back(shipment)
        shipment.release()

    @handle(InspectShipment)
    def handle_inspect(self, command):
        # The only shipment call reached is the ambiguous ``inspect``.
        shipment = Shipment(name="x")
        inspect_shipment(shipment)

    @handle(ReleaseShipment)
    def handle_release(self, command):
        shipment = Shipment(name="x")
        self._release(shipment)

    def _release(self, shipment):
        shipment.release()

    @handle(DispatchShipment)
    def handle_dispatch(self, command):
        # Both helpers live in another module, so neither is followed.
        shipment = Shipment(name="x")
        dispatch_shipment(shipment)
        helper_invokes_imported.dispatch_by_module(shipment)

    @handle(ProbeShipment)
    def handle_probe(self, command, other):
        shipment = Shipment(name="x")
        # A public method on ``self`` is not followed.
        self.archive_publicly(shipment)
        # A private method on another receiver is not followed.
        other._refund_privately(shipment)
        # A class of the module is not a helper.
        Refunder(shipment)
        # A helper name that a later assignment or import rebinds is not followed.
        refund_reassigned(shipment)
        refund_reimported(shipment)

        def nested(s):
            # A function nested in the handler method is not followed.
            s.refund()

        nested(shipment)
        # An ``async def`` helper is followed.
        audit_async(shipment)

    def archive_publicly(self, shipment):
        archive_async_helper(shipment)

    def _refund_privately(self, shipment):
        refund_unused(shipment)


class ShadowingCommandHandler(BaseCommandHandler):
    """Each method calls a local name that shares a module helper's name.

    The local name is not the module helper, so no method follows the helper.
    """

    @handle(ShadowByParameter)
    def handle_parameter(self, command, cancel_shipment=None):
        shipment = Shipment(name="x")
        cancel_shipment(shipment)

    @handle(ShadowByAssignment)
    def handle_assignment(self, command):
        shipment = Shipment(name="x")
        reserve_outer = lambda s: s
        reserve_outer(shipment)

    @handle(ShadowByNestedDef)
    def handle_nested_def(self, command):
        shipment = Shipment(name="x")

        def hold_until_done(s, depth):
            return s

        hold_until_done(shipment, 1)

    @handle(ShadowInHelper)
    def handle_in_helper(self, command):
        shipment = Shipment(name="x")
        track_through(shipment, lambda s: s)

    @handle(ShadowByGlobal)
    def handle_global(self, command):
        global hold_until_done
        shipment = Shipment(name="x")
        if command.shipment_id is None:
            hold_until_done = cancel_shipment
        hold_until_done(shipment, 1)


class Dispatcher(BaseProcessManager):
    shipment_id = Identifier()

    @handle(ShipmentCreated, start=True, correlate="shipment_id")
    def on_created(self, event):
        shipment = Shipment(name="pm")
        cancel_shipment(shipment)


class ShipmentView(BaseProjection):
    shipment_id = Identifier(identifier=True)
    name = String()


class ShipmentViewProjector(BaseProjector):
    @handle(ShipmentCreated)
    def project_created(self, event):
        shipment = Shipment(name="proj")
        self._reserve(shipment)

    def _reserve(self, shipment):
        reserve_outer(shipment)
