from fa_shop import product

from protean import Projection, Projector
from protean.fields import Identifier


class View(Projection):
    id = Identifier(identifier=True)


class Referrer(Projector, projector_for=View, aggregates=[product.Product]):
    pass
