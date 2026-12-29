from fa_shop import product

from protean import Projection, Projector
from protean.fields import auto


class View(Projection):
    id: str = auto(identifier=True)


class Referrer(Projector, projector_for=View, aggregates=[product.Product]):
    pass
