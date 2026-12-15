from protean import Aggregate, Domain, EventHandler

# --8<-- [start:imports]
from protean.fields import String

# --8<-- [end:imports]
# --8<-- [start:profile-imports]
from protean.server.subscription.profiles import SubscriptionProfile

# --8<-- [end:profile-imports]

domain = Domain(name="Orders")


# --8<-- [start:order]
class Order(Aggregate):
    status = String(default="PLACED")


# --8<-- [end:order]


# --8<-- [start:audit]
class AuditHandler(
    EventHandler,
    part_of=Order,
    subscription_config={
        "dlq_retention_hours": 720,
        "dlq_alert_threshold": 10,
    },
): ...


# --8<-- [end:audit]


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
