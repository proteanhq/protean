from fa_shop import product

from protean import Aggregate, apply


class Referrer(Aggregate, event_sourced=True):
    @apply
    def added(self, event: product.ProductAdded) -> None:
        pass
