"""Test the check that reports a Unit of Work the commit refuses for mixing an event-sourced append with a database write."""

import pytest

from protean import Domain
from protean.ir.builder import IRBuilder
from protean.ir.diagnostics import REGISTRY, DiagnosticCode
from protean.utils import fqn
from tests.ir.support import es_mixed_write_domain as mod

CODE = DiagnosticCode.ES_APPEND_MIXED_WITH_DATABASE_WRITE


def _domain(
    name: str,
    *,
    handlers: tuple[type, ...] = (),
    subscribers: tuple[type, ...] = (),
    idempotent: bool = True,
    command_processing: str = "sync",
    event_store: dict | None = None,
    databases: dict | None = None,
) -> Domain:
    domain = Domain(name=name, root_path=".")
    domain.config["command_processing"] = command_processing
    if event_store is not None:
        domain.config["event_store"] = event_store
    if databases is not None:
        domain.config["databases"] = databases
    domain.register(mod.Account, event_sourced=True)
    domain.register(mod.Ledger, event_sourced=True)
    domain.register(mod.Customer)
    domain.register(mod.AccountSummary)
    domain.register(mod.AccountOpened, part_of=mod.Account)
    domain.register(mod.LedgerOpened, part_of=mod.Ledger)
    domain.register(mod.OpenAccount, part_of=mod.Account)
    domain.register(mod.Deposit, part_of=mod.Account)
    domain.register(mod.Withdraw, part_of=mod.Account)
    domain.register(mod.RenameCustomer, part_of=mod.Customer)
    domain.register(mod.DepositHandler, part_of=mod.Account)
    for handler in handlers:
        domain.register(handler, part_of=mod.Account)
    for subscriber in subscribers:
        domain.register(subscriber, stream="bank", idempotent=idempotent)
    return domain


def _findings(report: dict) -> list[dict]:
    return [d for d in report["diagnostics"] if d["code"] == CODE]


class TestHandlerMix:
    def test_an_inline_mix_fails_the_check(self):
        report = _domain("InlineMix", handlers=(mod.InlineMixHandler,)).check(
            traverse=False
        )

        findings = _findings(report)
        assert len(findings) == 1
        d = findings[0]
        assert d["level"] == "error"
        assert d["category"] == "persistence"
        assert d["element"] == fqn(mod.InlineMixHandler)
        assert "`open_account`" in d["message"]
        assert "`Account`" in d["message"]
        assert "`Customer`" in d["message"]
        assert "one aggregate per Unit of Work" in d["message"]
        assert d["rule"]["fix"]
        assert report["counts"]["errors"] == 1
        assert report["status"] == "fail"
        # The diagnostic stays a diagnostic. ``errors`` holds validator errors.
        assert report["errors"] == []

    @pytest.mark.parametrize(
        "handler",
        [
            mod.NamedRepositoryMixHandler,
            mod.GlobalsImportMixHandler,
            mod.RepeatedWriteMixHandler,
        ],
        ids=["repo-local-name", "protean-utils-globals-import", "repeated-write"],
    )
    def test_other_spellings_of_the_mix_are_reported(self, handler):
        findings = _findings(
            _domain(handler.__name__, handlers=(handler,)).check(traverse=False)
        )

        assert len(findings) == 1
        assert "`on_opened`" in findings[0]["message"]
        assert "`Customer`" in findings[0]["message"]

    def test_a_projection_write_is_a_database_write(self):
        findings = _findings(
            _domain("ProjectionMix", handlers=(mod.ProjectionMixHandler,)).check(
                traverse=False
            )
        )

        assert len(findings) == 1
        assert "`AccountSummary`" in findings[0]["message"]

    @pytest.mark.parametrize(
        "handler",
        [
            mod.ReadsCustomerHandler,
            mod.TwoEventSourcedHandler,
            mod.HelperMixHandler,
            mod.BranchedRepositoryHandler,
            mod.NestedFunctionMixHandler,
            mod.NonElementRepositoryHandler,
            mod.CommandRepositoryHandler,
        ],
        ids=[
            "read-is-no-write",
            "two-event-sourced",
            "write-in-helper",
            "two-reaching-definitions",
            "write-in-nested-function",
            "unregistered-repository-class",
            "command-repository",
        ],
    )
    def test_no_report(self, handler):
        report = _domain(handler.__name__, handlers=(handler,)).check(traverse=False)

        assert _findings(report) == []
        assert report["counts"]["errors"] == 0

    def test_suppress_checks_silences_it(self):
        domain = Domain(name="Suppressed", root_path=".")
        domain.register(mod.Account, event_sourced=True)
        domain.register(mod.Customer)
        domain.register(mod.AccountOpened, part_of=mod.Account)
        domain.register(mod.OpenAccount, part_of=mod.Account)
        domain.register(
            mod.InlineMixHandler, part_of=mod.Account, suppress_checks=(CODE,)
        )

        report = domain.check(traverse=False)

        assert _findings(report) == []
        assert report["counts"]["errors"] == 0

    def test_lint_suppressions_silence_it(self):
        domain = _domain("LintSuppressed", handlers=(mod.InlineMixHandler,))
        domain.config["lint"] = {"suppressions": {str(CODE): 1}}

        report = domain.check(traverse=False)

        assert _findings(report) == []
        assert report["counts"]["errors"] == 0


class TestEventStoreConnection:
    @pytest.mark.sqlite
    def test_a_sql_store_on_the_default_database_shares_the_transaction(self, tmp_path):
        domain = _domain(
            "SqlShared",
            handlers=(mod.InlineMixHandler,),
            databases={
                "default": {
                    "provider": "sqlite",
                    "database_uri": f"sqlite:///{tmp_path / 'default.db'}",
                }
            },
            event_store={"provider": "sql"},
        )

        assert _findings(domain.check(traverse=False)) == []

    @pytest.mark.sqlite
    def test_a_sql_store_with_its_own_database_is_reported(self, tmp_path):
        domain = _domain(
            "SqlOwn",
            handlers=(mod.InlineMixHandler,),
            databases={
                "default": {
                    "provider": "sqlite",
                    "database_uri": f"sqlite:///{tmp_path / 'default.db'}",
                }
            },
            event_store={
                "provider": "sql",
                "database_uri": f"sqlite:///{tmp_path / 'events.db'}",
            },
        )

        assert len(_findings(domain.check(traverse=False))) == 1


class TestIdempotentSubscriber:
    def test_a_synchronous_process_fails_the_check(self):
        report = _domain("SubSync", subscribers=(mod.ProcessesDeposit,)).check(
            traverse=False
        )

        findings = _findings(report)
        assert len(findings) == 1
        d = findings[0]
        assert d["level"] == "error"
        assert d["element"] == fqn(mod.ProcessesDeposit)
        assert "`__call__`" in d["message"]
        assert "`Deposit`" in d["message"]
        assert "idempotency_key" in d["message"]
        assert "idempotent=True" in d["message"]
        assert report["status"] == "fail"

    @pytest.mark.parametrize(
        ("subscriber", "command_processing"),
        [
            (mod.ProcessesNamedDeposit, "sync"),
            (mod.ProcessesDepositSynchronously, "async"),
            (mod.ProcessesDepositSynchronouslyByPosition, "async"),
        ],
        ids=[
            "command-local-name",
            "asynchronous-false-keyword",
            "asynchronous-false-positional",
        ],
    )
    def test_other_synchronous_calls_are_reported(self, subscriber, command_processing):
        domain = _domain(
            subscriber.__name__,
            subscribers=(subscriber,),
            command_processing=command_processing,
        )

        findings = _findings(domain.check(traverse=False))
        assert len(findings) == 1
        assert "`Deposit`" in findings[0]["message"]

    @pytest.mark.parametrize(
        ("subscriber", "command_processing", "idempotent"),
        [
            (mod.ProcessesDeposit, "async", True),
            (mod.ProcessesDepositAsynchronously, "sync", True),
            (mod.ProcessesDeposit, "sync", False),
            (mod.ProcessesDepositWithFlag, "sync", True),
            (mod.ProcessesDepositWithOptions, "sync", True),
            (mod.ProcessesDepositThroughAttribute, "sync", True),
            (mod.ProcessesUnhandledCommand, "sync", True),
            (mod.ProcessesCommandFromPayload, "sync", True),
            (mod.ProcessesNonElement, "sync", True),
            (mod.ProcessesEvent, "sync", True),
            (mod.ProcessesStateBasedCommand, "sync", True),
        ],
        ids=[
            "async-config-no-argument",
            "asynchronous-true",
            "not-idempotent",
            "non-literal-asynchronous",
            "keyword-unpacking",
            "domain-on-self",
            "no-command-handler",
            "unresolved-command",
            "unregistered-class",
            "event-not-command",
            "state-based-command",
        ],
    )
    def test_no_report(self, subscriber, command_processing, idempotent):
        domain = _domain(
            subscriber.__name__,
            subscribers=(subscriber,),
            command_processing=command_processing,
            idempotent=idempotent,
        )

        assert _findings(domain.check(traverse=False)) == []


def test_the_code_is_an_error_level_lint():
    meta = REGISTRY[CODE]
    assert meta.level == "error"
    assert meta.category == "persistence"
    assert meta.kind == "lint"
    assert "idempotency_key" in meta.fix


def test_the_view_results_name_the_method_and_element_in_repr():
    domain = _domain(
        "ViewRepr",
        handlers=(mod.InlineMixHandler,),
        subscribers=(mod.ProcessesDeposit,),
    )
    domain.init(traverse=False)
    view = IRBuilder(domain).view

    writes = view.repository_writes(mod.InlineMixHandler)
    calls = view.process_calls(mod.ProcessesDeposit)

    assert [repr(write) for write in writes] == [
        f"<RepositoryWrite open_account {fqn(mod.Account)}>",
        f"<RepositoryWrite open_account {fqn(mod.Customer)}>",
    ]
    assert [repr(call) for call in calls] == [
        f"<ProcessCall __call__ {fqn(mod.Deposit)}>"
    ]
