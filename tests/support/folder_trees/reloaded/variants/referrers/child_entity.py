from fa_shop import product

from protean import Aggregate
from protean.fields import HasMany


class Referrer(Aggregate):
    parts = HasMany(product.Part)
