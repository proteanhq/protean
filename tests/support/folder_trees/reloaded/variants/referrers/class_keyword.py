from fa_shop import product

from protean import Entity


class Referrer(Entity, part_of=product.Product):
    pass
