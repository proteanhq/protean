from protean import Domain, Subscriber

domain = Domain(name="Partners")

# --8<-- [start:subscriber]
received: list[dict] = []


class ExternalEventSubscriber(Subscriber, broker="default", stream="external_events"):
    def __call__(self, payload: dict) -> None:
        received.append(payload)


# --8<-- [end:subscriber]

domain.init()
