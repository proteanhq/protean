"""Domain module for ``invokes`` edges reached through a handler's helpers.

The builder follows a call from a handler method into a function defined at
the top level of this module, and into a private method of the handler class
called on the method's first parameter. It follows each at any depth and visits
each function once, so a cycle of helpers ends. It does not follow a helper
imported from another module, or a name that another top-level statement
rebinds.

``Shipment`` holds uniquely named methods. ``Shipment.inspect`` and
``Parcel.inspect`` share a name, so a call to ``inspect`` is ambiguous. The
builder parses this source and runs none of it.
"""

import builtins

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Entity,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    handle,
)
from protean.fields import auto, field
from tests.ir.support import helper_invokes_imported
from tests.ir.support.helper_invokes_imported import dispatch_shipment


class ShipmentCreated(Event, part_of="Shipment"):
    shipment_id: str | None = None


class Shipment(Aggregate):
    name: str | None = field(max_length=50, default=None)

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


class Parcel(Entity, part_of=Shipment):
    label: str | None = field(max_length=50, default=None)

    def inspect(self):
        return self.label


class CancelShipment(Command, part_of="Shipment"):
    shipment_id: str | None = None


class ReserveShipment(Command, part_of="Shipment"):
    shipment_id: str | None = None


class HoldShipment(Command, part_of="Shipment"):
    shipment_id: str | None = None


class InspectShipment(Command, part_of="Shipment"):
    shipment_id: str | None = None


class ReleaseShipment(Command, part_of="Shipment"):
    shipment_id: str | None = None


class DispatchShipment(Command, part_of="Shipment"):
    shipment_id: str | None = None


class ProbeShipment(Command, part_of="Shipment"):
    shipment_id: str | None = None


class ShadowByParameter(Command, part_of="Shipment"):
    shipment_id: str | None = None


class ShadowByAssignment(Command, part_of="Shipment"):
    shipment_id: str | None = None


class ShadowByNestedDef(Command, part_of="Shipment"):
    shipment_id: str | None = None


class ShadowInHelper(Command, part_of="Shipment"):
    shipment_id: str | None = None


class ShadowByGlobal(Command, part_of="Shipment"):
    shipment_id: str | None = None


class RebindHelpers(Command, part_of="Shipment"):
    shipment_id: str | None = None


class LocalShadow(Command, part_of="Shipment"):
    shipment_id: str | None = None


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
    # A later top-level assignment rebinds the name. The call then resolves to
    # no function, so the builder does not follow it.
    shipment.refund()


refund_reassigned = refund_unused  # noqa: F811


def refund_reimported(shipment):
    # A later top-level import rebinds the name. The call then resolves to the
    # function of another module, so the builder does not follow it.
    shipment.refund()


from tests.ir.support.helper_invokes_imported import (
    dispatch_by_module as refund_reimported,  # noqa: F811
)


def refund_deleted(shipment):
    shipment.refund()


refund_kept = refund_deleted
del refund_deleted


def refund_looped(shipment):
    shipment.refund()


for refund_looped in (refund_unused,):  # noqa: B007
    pass


def refund_walrused(shipment):
    shipment.refund()


(refund_walrused := refund_unused)  # noqa: F811, PLW0131


def refund_conditional(shipment):
    shipment.refund()


if refund_kept is not None:

    def refund_conditional(shipment):
        shipment.refund()


def refund_assigned_later(shipment):
    shipment.refund()


def refund_imported_later(shipment):
    shipment.refund()


# The call still resolves to each ``def`` above, so only the helper table drops
# these names.
if refund_kept is not None:
    refund_assigned_later = refund_unused
    from tests.ir.support.helper_invokes_imported import (
        dispatch_by_module as refund_imported_later,
    )


def refund_defaulted(shipment):
    shipment.refund()


def default_rebinder(shipment, fallback=(refund_defaulted := refund_unused)):  # noqa: F811
    # The walrus in the default rebinds the module's ``refund_defaulted``.
    return fallback


def refund_through_global(shipment):
    shipment.refund()


def audit_declared(shipment):
    shipment.audit()


def audit_comprehended(shipment):
    shipment.audit()


# A comprehension target binds the name only inside the comprehension.
comprehended = [audit_comprehended.__name__ for audit_comprehended in ()]


def cancel_then_audit(shipment):
    shipment.cancel()


def cancel_then_audit(shipment):  # noqa: F811
    # Python calls this last definition.
    shipment.audit()


def refund_through_self(self, shipment):
    # A module helper is not a method, so its ``self._refund`` is not followed.
    self._refund(shipment)


def refund_through_parameter(shipment, refund_unused):
    # The parameter shadows the module's ``refund_unused``.
    refund_unused(shipment)


class ShipmentCommandHandler(CommandHandler, part_of="Shipment"):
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


class ShadowingCommandHandler(CommandHandler, part_of="Shipment"):
    """Each method calls a local name that shares a module helper's name.

    The local name is not the module helper, so no method follows the helper.
    """

    @handle(ShadowByParameter)
    def handle_parameter(self, command, cancel_shipment=None):
        shipment = Shipment(name="x")
        shipment.track()
        cancel_shipment(shipment)

    @handle(ShadowByAssignment)
    def handle_assignment(self, command):
        shipment = Shipment(name="x")
        shipment.track()
        reserve_outer = lambda s: s
        reserve_outer(shipment)

    @handle(ShadowByNestedDef)
    def handle_nested_def(self, command):
        shipment = Shipment(name="x")
        shipment.track()

        def hold_until_done(s, depth):
            return s

        hold_until_done(shipment, 1)

    @handle(ShadowInHelper)
    def handle_in_helper(self, command):
        shipment = Shipment(name="x")
        shipment.track()
        refund_through_parameter(shipment, lambda s: s)

    @handle(ShadowByGlobal)
    def handle_global(self, command):
        global refund_through_global
        shipment = Shipment(name="x")
        shipment.track()
        if command.shipment_id is None:
            refund_through_global = refund_unused
        refund_through_global(shipment)

    def handle_annotation(self, command):
        shipment = Shipment(name="x")
        shipment.track()
        # The bare annotation makes the name local to the method.
        cancel_shipment: object
        cancel_shipment(shipment)  # noqa: F821


class RebindingCommandHandler(CommandHandler, part_of="Shipment"):
    """Most methods call ``Shipment.track`` directly and one helper that is not followed.

    The helper would reach ``Shipment.refund``, so a method that follows it
    records ``refund`` beside ``track``. A method that reaches ``audit`` or
    ``refund`` alone shows a helper that is followed.
    """

    @handle(RebindHelpers)
    def handle_deleted(self, command):
        shipment = Shipment(name="x")
        shipment.track()
        refund_deleted(shipment)  # noqa: F821

    def call_looped(self, shipment):
        shipment.track()
        refund_looped(shipment)

    def call_walrused(self, shipment):
        shipment.track()
        refund_walrused(shipment)

    def call_conditional(self, shipment):
        shipment.track()
        refund_conditional(shipment)

    def call_assigned_later(self, shipment):
        shipment.track()
        refund_assigned_later(shipment)

    def call_imported_later(self, shipment):
        shipment.track()
        refund_imported_later(shipment)

    def call_defaulted(self, shipment):
        shipment.track()
        refund_defaulted(shipment)

    def call_rebound_through_global(self, shipment):
        # ``ShadowingCommandHandler.handle_global`` rebinds the module name.
        shipment.track()
        refund_through_global(shipment)

    def call_declared_global(self, shipment):
        # The declaration alone leaves the name on the module's function.
        global audit_declared  # noqa: PLW0602
        audit_declared(shipment)

    def call_comprehended(self, shipment):
        audit_comprehended(shipment)

    def call_duplicate(self, shipment):
        # Only the last ``cancel_then_audit`` is followed.
        cancel_then_audit(shipment)

    def call_private_duplicate(self, shipment):
        # A private method defined twice is not followed.
        shipment.track()
        self._cancel_then_audit(shipment)

    def _cancel_then_audit(self, shipment):
        shipment.cancel()

    def _cancel_then_audit(self, shipment):
        shipment.audit()

    def call_reassigned_private(self, shipment):
        shipment.track()
        self._reassigned(shipment)

    def _reassigned(self, shipment):
        shipment.refund()

    _reassigned = _cancel_then_audit

    def call_dunder(self, shipment):
        shipment.track()
        self.__refunds__(shipment)

    def __refunds__(self, shipment):
        shipment.refund()

    def call_module_helper_on_self(self, shipment):
        shipment.track()
        refund_through_self(self, shipment)

    def call_after_rebinding_self(self, shipment, other):
        shipment.track()
        self = other  # noqa: PLW0642
        self._refund(shipment)

    def call_in_comprehension(self, shipment, others):
        shipment.track()
        return [self._refund(shipment) for self in others]

    def call_through_this(this, shipment):
        # The first parameter receives the instance, whatever its name.
        this._refund(shipment)

    @staticmethod
    def _static_caller(shipment):
        shipment.track()
        # A static method has no instance parameter, so nothing is followed.
        shipment._refund(shipment)

    @builtins.staticmethod
    def _static_dotted(shipment, other):
        shipment.track()
        shipment._refund(other)

    @classmethod
    def _class_caller(cls, shipment):
        # A class method receives the class, and a call on it is followed.
        shipment.track()
        cls._refund_for_class(shipment)

    @classmethod
    def _refund_for_class(cls, shipment):
        shipment.refund()

    def _refund(self, shipment):
        shipment.refund()

    def _no_instance(*shipments):
        # With no positional parameter there is no instance name to follow.
        shipments[0].track()
        shipments[0]._refund(shipments[0])


class Dispatcher(ProcessManager):
    shipment_id: str | None = None

    @handle(ShipmentCreated, start=True, correlate="shipment_id")
    def on_created(self, event):
        shipment = Shipment(name="pm")
        cancel_shipment(shipment)


class ShipmentView(Projection):
    shipment_id: str = auto(identifier=True)
    name: str | None = None


class ShipmentViewProjector(
    Projector, projector_for=ShipmentView, aggregates=[Shipment]
):
    @handle(ShipmentCreated)
    def project_created(self, event):
        shipment = Shipment(name="proj")
        self._reserve(shipment)

    def _reserve(self, shipment):
        reserve_outer(shipment)


class ShipmentEventHandler(EventHandler, part_of=Shipment):
    @handle(ShipmentCreated)
    def on_created(self, event):
        shipment = Shipment(name="eh")
        self._settle(shipment)

    def _settle(self, shipment):
        cancel_shipment(shipment)


def build_local_handler():
    def cancel_shipment(shipment):
        # The handler's call reaches this function, not the module's.
        return shipment

    class LocalCommandHandler(CommandHandler, part_of="Shipment"):
        @handle(LocalShadow)
        def handle_local(self, command):
            shipment = Shipment(name="x")
            shipment.track()
            cancel_shipment(shipment)
            self._refund_locally(shipment)

        def _refund_locally(self, shipment):
            shipment.refund()

    return LocalCommandHandler


LocalCommandHandler = build_local_handler()
