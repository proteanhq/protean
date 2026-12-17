from protean import Aggregate, Event, EventHandler
from protean.fields import Identifier, String
from protean.utils.mixins import handle


class User(Aggregate):
    email: String()
    name: String()


class Registered(Event, part_of=User):
    user_id: Identifier()
    email: String()


class AddressChanged(Event, part_of=User):
    user_id: Identifier()
    full_address: String()


class UserEventHandlers(EventHandler, part_of=User):
    @handle(Registered)
    def send_email_notification(self, event: Registered) -> None:
        pass


class UserEventHandlersForTwoEvents(EventHandler, part_of=User):
    @handle(Registered)
    def send_email_notification(self, event: Registered) -> None:
        pass

    @handle(AddressChanged)
    def updated_billing_address(self, event: AddressChanged) -> None:
        pass


class UserEventHandlersWithTwoRegisteredHandlers(EventHandler, part_of=User):
    @handle(Registered)
    def send_email_notification(self, event: Registered) -> None:
        pass

    @handle(Registered)
    def provision_user_accounts(self, event: Registered) -> None:
        pass


def test_that_a_handler_is_recorded_against_event_handler(test_domain):
    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(UserEventHandlers)
    test_domain.init(traverse=False)

    assert Registered.__type__ in UserEventHandlers._handlers


def test_that_multiple_handlers_can_be_recorded_against_event_handler(test_domain):
    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(AddressChanged)
    test_domain.register(UserEventHandlersForTwoEvents)
    test_domain.init(traverse=False)

    assert set(UserEventHandlersForTwoEvents._handlers) == {
        Registered.__type__,
        AddressChanged.__type__,
    }

    assert len(UserEventHandlersForTwoEvents._handlers[Registered.__type__]) == 1
    assert len(UserEventHandlersForTwoEvents._handlers[AddressChanged.__type__]) == 1
    assert (
        next(iter(UserEventHandlersForTwoEvents._handlers[Registered.__type__]))
        == UserEventHandlersForTwoEvents.send_email_notification
    )
    assert (
        next(iter(UserEventHandlersForTwoEvents._handlers[AddressChanged.__type__]))
        == UserEventHandlersForTwoEvents.updated_billing_address
    )


def test_that_multiple_handlers_can_be_recorded_against_the_same_event(test_domain):
    test_domain.register(User)
    test_domain.register(Registered)
    test_domain.register(UserEventHandlersWithTwoRegisteredHandlers)
    test_domain.init(traverse=False)

    # Both methods handle `Registered`, so the map holds one key.
    assert len(UserEventHandlersWithTwoRegisteredHandlers._handlers) == 1

    handlers_for_registered = UserEventHandlersWithTwoRegisteredHandlers._handlers[
        Registered.__type__
    ]
    assert len(handlers_for_registered) == 2
    assert all(
        handler_method in handlers_for_registered
        for handler_method in [
            UserEventHandlersWithTwoRegisteredHandlers.send_email_notification,
            UserEventHandlersWithTwoRegisteredHandlers.provision_user_accounts,
        ]
    )
