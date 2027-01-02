from protean import Aggregate, Domain, EventHandler

# --8<-- [start:profile-imports]
from protean.server.subscription.profiles import SubscriptionProfile

# --8<-- [end:profile-imports]

domain = Domain(name="Orders")

# --8<-- [start:outbox]
domain.config["outbox"]["enabled"] = True
# --8<-- [end:outbox]


# --8<-- [start:profile]
class Order(Aggregate): ...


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
