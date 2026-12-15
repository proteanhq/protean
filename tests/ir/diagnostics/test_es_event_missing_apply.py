from protean import Aggregate, Domain, Event
from protean.core.aggregate import apply
from protean.fields import Identifier
from protean.fields.simple import Float, String
from protean.ir.builder import IRBuilder
from tests.ir.diagnostics._helpers import (
    build_diagnostics_test_domain,
)


class WalletCreated(Event, part_of="Wallet"):
    wallet_id = Identifier(identifier=True)


class FundsAdded(Event, part_of="Wallet"):
    amount = Float(required=True)


class Wallet(Aggregate, event_sourced=True):
    balance = Float(default=0.0)

    @apply
    def created(self, event: WalletCreated) -> None:
        pass


class AccountOpened(Event, part_of="Account"):
    holder = String(required=True)


class Account(Aggregate, event_sourced=True, fact_events=True):
    holder = String(max_length=100, required=True)

    @apply
    def opened(self, event: AccountOpened) -> None:
        self.holder = event.holder


class TestEsEventMissingApply:
    def test_missing_apply_detected(self):
        domain = Domain(name="EsMissing", root_path=".")
        try:
            domain.register(WalletCreated)

            domain.register(FundsAdded)

            domain.register(Wallet)

            # FundsAdded has no @apply method.

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            missing = [
                d for d in ir["diagnostics"] if d["code"] == "ES_EVENT_MISSING_APPLY"
            ]
            assert len(missing) == 1
            assert "FundsAdded" in missing[0]["element"]
            assert missing[0]["level"] == "warning"
            assert "Wallet" in missing[0]["message"]
            assert "@apply handler" in missing[0]["message"]
        finally:
            domain.close()

    def test_no_missing_apply_when_every_event_has_apply(self):
        from tests.ir.elements import build_es_aggregate_domain

        domain = build_es_aggregate_domain()
        ir = IRBuilder(domain).build()
        missing = [
            d for d in ir["diagnostics"] if d["code"] == "ES_EVENT_MISSING_APPLY"
        ]
        assert len(missing) == 0

    def test_non_es_aggregate_not_checked(self):
        domain = build_diagnostics_test_domain()
        ir = IRBuilder(domain).build()
        missing = [
            d for d in ir["diagnostics"] if d["code"] == "ES_EVENT_MISSING_APPLY"
        ]
        assert len(missing) == 0

    def test_fact_events_excluded_from_apply_check(self):
        domain = Domain(name="EsFact", root_path=".")
        try:
            domain.register(AccountOpened)

            domain.register(Account)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            missing = [
                d for d in ir["diagnostics"] if d["code"] == "ES_EVENT_MISSING_APPLY"
            ]
            assert len(missing) == 0
        finally:
            domain.close()
