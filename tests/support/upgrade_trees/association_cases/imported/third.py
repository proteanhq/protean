from first import Order, d

from protean.fields import Reference


@d.aggregate
class Parcel:
    buyer = Reference(Order)
