from protean import Domain, Subscriber

domain = Domain(name="ecommerce")


# --8<-- [start:subscriber]
external_orders: list[dict] = []


class ExternalOrderSubscriber(Subscriber, broker="default", stream="external_orders"):
    def __call__(self, payload: dict) -> None:
        external_orders.append(payload)


# --8<-- [end:subscriber]

domain.init()
