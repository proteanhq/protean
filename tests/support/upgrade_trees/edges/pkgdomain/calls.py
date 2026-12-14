from vendor.things import Thing

from pkgdomain import domain, models
from pkgdomain.models import Order

domain.register(Order)
domain.register(Thing)
domain.register(models.Order)
domain.aggregate(models.Order, stream_category="orders")
