import logging

from protean import Aggregate, Event
from protean.core.aggregate import apply
from protean.fields import auto


class Deposited(Event, part_of="Account"):
    account_id: str | None = None
    amount: int | None = None


class Withdrawn(Event, part_of="Account"):
    account_id: str | None = None
    amount: int | None = None


class Account(Aggregate, event_sourced=True):
    account_id: str = auto(identifier=True)
    balance: int = 0

    @apply
    def deposited(self, event: Deposited) -> None:
        self.balance += event.amount


class FullAccountDeposited(Event, part_of="FullAccount"):
    account_id: str | None = None
    amount: int | None = None


class FullAccountWithdrawn(Event, part_of="FullAccount"):
    account_id: str | None = None
    amount: int | None = None


class FullAccount(Aggregate, event_sourced=True):
    account_id: str = auto(identifier=True)
    balance: int = 0

    @apply
    def deposited(self, event: FullAccountDeposited) -> None:
        self.balance += event.amount

    @apply
    def withdrawn(self, event: FullAccountWithdrawn) -> None:
        self.balance -= event.amount


class RegularAggregate(Aggregate):
    name: str | None = None


class SomethingHappened(Event, part_of=RegularAggregate):
    name: str | None = None


class OtherAggregate(Aggregate):
    name: str | None = None


class OtherEvent(Event, part_of=OtherAggregate):
    name: str | None = None


class Ledger(Aggregate, event_sourced=True):
    ledger_id: str = auto(identifier=True)


class EntryRecorded(Event, part_of=Ledger):
    ledger_id: str | None = None


class Wallet(Aggregate, event_sourced=True, fact_events=True):
    wallet_id: str = auto(identifier=True)
    balance: int = 0


class WalletCreated(Event, part_of=Wallet):
    wallet_id: str | None = None


class TestMissingApplyValidation:
    def test_event_without_apply_warns_at_init(self, test_domain, caplog):
        test_domain.register(Account)
        test_domain.register(Deposited)
        # `Account` has no `@apply` handler for `Withdrawn`.
        test_domain.register(Withdrawn)

        with caplog.at_level(logging.WARNING, logger="protean.domain"):
            test_domain.init(traverse=False)

        assert any(
            "Withdrawn" in r.message
            and "Account" in r.message
            and "@apply handler" in r.message
            for r in caplog.records
        )

    def test_all_events_with_apply_no_warning(self, test_domain, caplog):
        test_domain.register(FullAccount)
        test_domain.register(FullAccountDeposited)
        test_domain.register(FullAccountWithdrawn)

        with caplog.at_level(logging.WARNING, logger="protean.domain"):
            test_domain.init(traverse=False)

        assert not any("@apply handler" in r.message for r in caplog.records)

    def test_non_es_aggregate_events_not_checked(self, test_domain, caplog):
        test_domain.register(RegularAggregate)
        test_domain.register(SomethingHappened)

        with caplog.at_level(logging.WARNING, logger="protean.domain"):
            test_domain.init(traverse=False)

        assert not any("@apply handler" in r.message for r in caplog.records)

    def test_event_from_different_aggregate_not_warned(self, test_domain, caplog):
        test_domain.register(Account)
        test_domain.register(Deposited)
        test_domain.register(OtherAggregate)
        test_domain.register(OtherEvent)

        with caplog.at_level(logging.WARNING, logger="protean.domain"):
            test_domain.init(traverse=False)

        # `Deposited` has an `@apply` handler. `OtherAggregate` is not event-sourced.
        assert not any("@apply handler" in r.message for r in caplog.records)

    def test_warning_message_names_event_and_aggregate(self, test_domain, caplog):
        test_domain.register(Ledger)
        test_domain.register(EntryRecorded)

        with caplog.at_level(logging.WARNING, logger="protean.domain"):
            test_domain.init(traverse=False)

        matching = [
            r
            for r in caplog.records
            if "EntryRecorded" in r.message and "Ledger" in r.message
        ]
        assert len(matching) == 1

    def test_fact_events_excluded_from_check(self, test_domain, caplog):
        test_domain.register(Wallet)
        test_domain.register(WalletCreated)

        with caplog.at_level(logging.WARNING, logger="protean.domain"):
            test_domain.init(traverse=False)

        # `WalletCreated` has no `@apply` handler.
        assert any("WalletCreated" in r.message for r in caplog.records)
        assert not any("FactEvent" in r.message for r in caplog.records)
