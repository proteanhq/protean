from protean import Aggregate, Domain, EventHandler
from protean.fields import String

# --8<-- [start:profile-imports]
from protean.server.subscription.profiles import SubscriptionProfile

# --8<-- [end:profile-imports]

domain = Domain(name="Orders")


class Order(Aggregate):
    status = String(default="PLACED")


# --8<-- [start:profile]
class OrderEventHandler(
    EventHandler,
    part_of=Order,
    subscription_profile=SubscriptionProfile.PRODUCTION,
): ...


# --8<-- [end:profile]


# --8<-- [start:override]
class BulkOrderHandler(
    EventHandler,
    part_of=Order,
    subscription_profile=SubscriptionProfile.PRODUCTION,
    subscription_config={"messages_per_tick": 50},
): ...


# --8<-- [end:override]

domain.init()
