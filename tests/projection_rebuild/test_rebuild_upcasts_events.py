"""A rebuild replays stored events through the domain's upcasters."""

import pytest

from protean import (
    Aggregate,
    Domain,
    Event,
    Projection,
    Projector,
    Upcaster,
    current_domain,
)
from protean.core.projector import on
from protean.fields import Identifier, String
from protean.utils.eventing import Message


class Account(Aggregate):
    name: String()


class Opened(Event, part_of=Account):
    __version__ = 2

    account_id: Identifier(required=True)
    name: String()
    currency: String(required=True)


class UpcastOpenedV1ToV2(Upcaster, event_type=Opened, from_version=1, to_version=2):
    def upcast(self, data: dict) -> dict:
        return {**data, "currency": "USD"}


class AccountView(Projection):
    account_id: Identifier(identifier=True)
    currency: String()


class AccountViewProjector(Projector, projector_for=AccountView, aggregates=[Account]):
    @on(Opened)
    def on_opened(self, event: Opened) -> None:
        current_domain.repository_for(AccountView).add(
            AccountView(account_id=event.account_id, currency=event.currency)
        )


def _v1_opened_message() -> Message:
    # The same event as stored before its version bump.
    old_domain = Domain(name="Rebuild")
    try:

        class Opened(Event, domain=old_domain, part_of=Account):
            account_id: Identifier(required=True)
            name: String()

        old_domain.register(Account)
        old_domain.init(traverse=False)
        with old_domain.domain_context():
            account = Account(name="Old")
            account.raise_(Opened(account_id=account.id, name="Old"))
            return Message.from_domain_object(account._events[-1])
    finally:
        old_domain.close()


@pytest.mark.no_test_domain
def test_rebuild_replays_an_older_event_version_through_its_upcaster():
    # Both domains register ``Account``, so the old one closes first.
    message = _v1_opened_message()
    assert message.metadata.headers.type == "Rebuild.Opened.v1"

    domain = Domain(name="Rebuild")
    try:
        domain.register(Account)
        domain.register(Opened)
        domain.register(UpcastOpenedV1ToV2)
        domain.register(AccountView)
        domain.register(AccountViewProjector)
        domain.init(traverse=False)

        with domain.domain_context():
            domain.event_store._adapter.write_message(
                message.metadata.headers.stream,
                message.metadata.headers.type,
                message.data,
                metadata=message.metadata.to_dict(),
            )

            result = domain.rebuild_projection(AccountView)

            assert result.success
            view = current_domain.repository_for(AccountView).get(
                message.data["account_id"]
            )
            assert view.currency == "USD"
    finally:
        domain.close()
