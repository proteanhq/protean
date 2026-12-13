"""Helpers in another module than the handler that calls them.

The builder does not follow a helper imported from another module, so a handler
that reaches ``Shipment.dispatch`` only through these functions gets no
``invokes`` edge for it.
"""


def dispatch_shipment(shipment):
    shipment.dispatch()


def dispatch_by_module(shipment):
    shipment.dispatch()
