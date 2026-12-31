from protean import Aggregate, Domain, Event
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from tests.ir.diagnostics._helpers import (
    _codes_for,
)


class Account(Aggregate, event_sourced=True):
    balance: float | None = None


class Deposited(Event, part_of=Account):
    amount: float | None = None


class AccountNotEventSourced(Aggregate):
    balance: float | None = None


class AccountWithFactEvents(Aggregate, event_sourced=True, fact_events=True):
    balance: float | None = None


class BaseAccount(Aggregate, abstract=True, event_sourced=True):
    balance: float | None = None


class SavingsAccount(BaseAccount, event_sourced=True):
    pass


class AccountWithSuppressChecks(
    Aggregate,
    event_sourced=True,
    suppress_checks=["ES_AGGREGATE_NO_EVENTS"],
):
    balance: float | None = None


class Ledger(Aggregate, event_sourced=True):
    balance: float | None = None


class TestESAggregateNoEvents:
    def test_es_aggregate_without_events_flagged(self):
        domain = Domain(name="ESNoEvents", root_path=".")
        try:
            domain.register(Account)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            diags = [
                d for d in ir["diagnostics"] if d["code"] == "ES_AGGREGATE_NO_EVENTS"
            ]
            assert len(diags) == 1
            d = diags[0]
            assert d["element"] == fqn(Account)
            assert d["level"] == "warning"
            assert d["category"] == "aggregate_design"
            assert d["rule"]["rationale"]
            assert d["rule"]["fix"]
            assert d["suggestion"] == d["rule"]["fix"]
        finally:
            domain.close()

    def test_es_aggregate_with_event_not_flagged(self):
        domain = Domain(name="ESWithEvent", root_path=".")
        try:
            domain.register(Account)

            domain.register(Deposited)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "ES_AGGREGATE_NO_EVENTS" not in codes
        finally:
            domain.close()

    def test_non_event_sourced_without_events_not_flagged(self):
        domain = Domain(name="NonESNoEvents", root_path=".")
        try:
            domain.register(AccountNotEventSourced)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = [d["code"] for d in ir["diagnostics"]]
            assert "ES_AGGREGATE_NO_EVENTS" not in codes
        finally:
            domain.close()

    def test_fact_events_do_not_count_as_domain_events(self):
        """Replaying a fact event cannot rebuild an event-sourced aggregate.

        The IR still lists the fact event in ``cluster["events"]``.
        """
        domain = Domain(name="ESFactOnly", root_path=".")
        try:
            domain.register(AccountWithFactEvents)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            diags = [
                d for d in ir["diagnostics"] if d["code"] == "ES_AGGREGATE_NO_EVENTS"
            ]
            assert len(diags) == 1
            assert diags[0]["element"] == fqn(AccountWithFactEvents)
        finally:
            domain.close()

    def test_only_the_concrete_subclass_of_an_abstract_aggregate_is_flagged(self):
        domain = Domain(name="ESAbstract", root_path=".")
        try:
            domain.register(SavingsAccount)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            flagged = [
                d["element"]
                for d in ir["diagnostics"]
                if d["code"] == "ES_AGGREGATE_NO_EVENTS"
            ]
            assert flagged == [fqn(SavingsAccount)]
        finally:
            domain.close()

    def test_suppress_checks_drops_code(self):
        domain = Domain(name="ESSuppress", root_path=".")
        try:
            domain.register(AccountWithSuppressChecks)

            domain.register(Ledger)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            # Ledger has the same shape and is still flagged, so the suppression
            # covers Account only.
            assert "ES_AGGREGATE_NO_EVENTS" not in _codes_for(ir, "Account")
            assert "ES_AGGREGATE_NO_EVENTS" in _codes_for(ir, "Ledger")
        finally:
            domain.close()
