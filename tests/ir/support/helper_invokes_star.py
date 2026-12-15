"""A handler module with a top-level ``*`` import.

A ``*`` import can bind any name, so the builder follows no top-level function
of this module.
"""

from protean import Command, CommandHandler, handle
from protean.fields import Identifier
from tests.ir.support.helper_invokes_domain import Shipment
from tests.ir.support.helper_invokes_imported import *


class StarProbe(Command, part_of="Shipment"):
    shipment_id = Identifier()


def refund_starred(shipment):
    shipment.refund()


class StarCommandHandler(CommandHandler, part_of="Shipment"):
    @handle(StarProbe)
    def handle_star(self, command):
        shipment = Shipment(name="x")
        shipment.track()
        refund_starred(shipment)
