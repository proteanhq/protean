"""A handler module with a top-level ``*`` import.

A ``*`` import can bind any name, so the builder follows no top-level function
of this module.
"""

from protean import handle
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.fields import Identifier
from tests.ir.support.helper_invokes_domain import Shipment
from tests.ir.support.helper_invokes_imported import *


class StarProbe(BaseCommand):
    shipment_id = Identifier()


def refund_starred(shipment):
    shipment.refund()


class StarCommandHandler(BaseCommandHandler):
    @handle(StarProbe)
    def handle_star(self, command):
        shipment = Shipment(name="x")
        shipment.track()
        refund_starred(shipment)
