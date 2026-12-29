# --8<-- [start:elements]
from protean import Aggregate, Domain, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import auto

domain = Domain(name="Catalog")


class Product(Aggregate):
    name: str


class ReviewApproved(Event, part_of=Product):
    review_id: str
    product_id: str


class ProductStats(Projection):
    product_id: str = auto(identifier=True)
    total_reviews: int = 0


# --8<-- [end:elements]


# --8<-- [start:projector]
class RatingProjector(
    Projector,
    projector_for=ProductStats,
    aggregates=[Product],
    idempotent=True,
):
    @on(ReviewApproved)
    def on_review_approved(self, event: ReviewApproved):
        repository = current_domain.repository_for(ProductStats)
        stats = repository.get(event.product_id)
        stats.total_reviews += 1  # applied exactly once per event
        repository.add(stats)


# --8<-- [end:projector]

domain.init()
