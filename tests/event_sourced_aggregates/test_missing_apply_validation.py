import logging

from protean import Aggregate, Event
from protean.core.aggregate import apply
from protean.fields import Identifier, Integer, String


class Deposited(Event):
    account_id: Identifier()
    amount: Integer()


class Withdrawn(Event):
    account_id: Identifier()
    amount: Integer()


class Account(Aggregate):
    account_id: Identifier(identifier=True)
    balance: Integer(default=0)

    @apply
    def deposited(self, event: Deposited) -> None:
        self.balance += event.amount


class TestMissingApplyValidation:
    def test_event_without_apply_warns_at_init(self, test_domain, caplog):
        test_domain.register(Account, event_sourced=True)
        test_domain.register(Deposited, part_of=Account)
        # `Account` has no `@apply` handler for `Withdrawn`.
        test_domain.register(Withdrawn, part_of=Account)

        with caplog.at_level(logging.WARNING, logger="protean.domain"):
            test_domain.init(traverse=False)

        assert any(
            "Withdrawn" in r.message
            and "Account" in r.message
            and "@apply handler" in r.message
            for r in caplog.records
        )

    def test_all_events_with_apply_no_warning(self, test_domain, caplog):
        class FullAccount(Aggregate, event_sourced=True):
            account_id: Identifier(identifier=True)
            balance: Integer(default=0)

            @apply
            def deposited(self, event: Deposited) -> None:
                self.balance += event.amount

            @apply
            def withdrawn(self, event: Withdrawn) -> None:
                self.balance -= event.amount

        test_domain.register(FullAccount)
        test_domain.register(Deposited, part_of=FullAccount)
        test_domain.register(Withdrawn, part_of=FullAccount)

        with caplog.at_level(logging.WARNING, logger="protean.domain"):
            test_domain.init(traverse=False)

        assert not any("@apply handler" in r.message for r in caplog.records)

    def test_non_es_aggregate_events_not_checked(self, test_domain, caplog):
        class RegularAggregate(Aggregate):
            name: String()

        class SomethingHappened(Event, part_of=RegularAggregate):
            name: String()

        test_domain.register(RegularAggregate)
        test_domain.register(SomethingHappened)

        with caplog.at_level(logging.WARNING, logger="protean.domain"):
            test_domain.init(traverse=False)

        assert not any("@apply handler" in r.message for r in caplog.records)

    def test_event_from_different_aggregate_not_warned(self, test_domain, caplog):
        class OtherAggregate(Aggregate):
            name: String()

        class OtherEvent(Event, part_of=OtherAggregate):
            name: String()

        test_domain.register(Account, event_sourced=True)
        test_domain.register(Deposited, part_of=Account)
        test_domain.register(OtherAggregate)
        test_domain.register(OtherEvent)

        with caplog.at_level(logging.WARNING, logger="protean.domain"):
            test_domain.init(traverse=False)

        # `Deposited` has an `@apply` handler. `OtherAggregate` is not event-sourced.
        assert not any("@apply handler" in r.message for r in caplog.records)

    def test_warning_message_names_event_and_aggregate(self, test_domain, caplog):
        class Ledger(Aggregate, event_sourced=True):
            ledger_id: Identifier(identifier=True)

        class EntryRecorded(Event, part_of=Ledger):
            ledger_id: Identifier()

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
        class Wallet(Aggregate, event_sourced=True, fact_events=True):
            wallet_id: Identifier(identifier=True)
            balance: Integer(default=0)

        class WalletCreated(Event, part_of=Wallet):
            wallet_id: Identifier()

        test_domain.register(Wallet)
        test_domain.register(WalletCreated)

        with caplog.at_level(logging.WARNING, logger="protean.domain"):
            test_domain.init(traverse=False)

        # `WalletCreated` has no `@apply` handler.
        assert any("WalletCreated" in r.message for r in caplog.records)
        assert not any("FactEvent" in r.message for r in caplog.records)
