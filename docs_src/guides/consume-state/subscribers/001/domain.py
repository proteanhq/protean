# --8<-- [start:config]
from protean import Domain, Subscriber

domain = Domain(
    name="Analytics",
    config={
        "brokers": {
            "default": {"provider": "inline"},
            "analytics": {"provider": "inline"},
        },
    },
)
# --8<-- [end:config]


# --8<-- [start:stream]
class ExternalOrderSubscriber(Subscriber, stream="external_orders"):
    def __call__(self, payload: dict) -> None: ...


# --8<-- [end:stream]


# --8<-- [start:broker]
# Uses the default broker
class OrderSubscriber(Subscriber, stream="order_events"):
    def __call__(self, payload: dict) -> None: ...


# Uses a specific named broker
class AnalyticsSubscriber(Subscriber, stream="analytics_events", broker="analytics"):
    def __call__(self, payload: dict) -> None: ...


# --8<-- [end:broker]

domain.init()
