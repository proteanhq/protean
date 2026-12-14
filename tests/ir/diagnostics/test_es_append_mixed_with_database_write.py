"""Test the check that reports a Unit of Work the commit refuses for mixing an event-sourced append with a database write."""

from collections.abc import Iterator

import pytest

from protean import Domain
from protean.ir.builder import IRBuilder
from protean.ir.diagnostics import REGISTRY, DiagnosticCode
from protean.utils import fqn
from tests.ir.support import es_mixed_write_domain as mod

CODE = DiagnosticCode.ES_APPEND_MIXED_WITH_DATABASE_WRITE

# The domains a test built. The support module's classes belong to one live
# domain at a time, so each test closes its domains when it ends.
_built: list[Domain] = []


@pytest.fixture(autouse=True)
def _close_built_domains() -> Iterator[None]:
    yield
    while _built:
        _built.pop().close()


def _new_domain(name: str) -> Domain:
    domain = Domain(name=name, root_path=".")
    _built.append(domain)
    return domain


def _domain(
    name: str,
    *,
    handlers: tuple[type, ...] = (),
    subscribers: tuple[type, ...] = (),
    idempotent: bool = True,
    command_processing: str | None = "sync",
    event_store: object = None,
    databases: dict | None = None,
    others: tuple[tuple[type, dict], ...] = (),
) -> Domain:
    """Build the test domain.

    ``command_processing=None`` keeps the default config value. ``others``
    registers each class with its own options.
    """
    domain = _new_domain(name)
    if command_processing is not None:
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
    domain.register(mod.RenameCustomerHandler, part_of=mod.Customer)
    for cls, options in others:
        domain.register(cls, **options)
    for handler in handlers:
        domain.register(handler, part_of=mod.Account)
    for subscriber in subscribers:
        domain.register(subscriber, stream="bank", idempotent=idempotent)
    return domain


def _findings(report: dict) -> list[dict]:
    return [d for d in report["diagnostics"] if d["code"] == CODE]


def _assert_no_finding(report: dict) -> None:
    """Assert the rule ran and reported nothing.

    ``check()`` turns an exception in the IR build into an ``errors`` entry
    and returns no diagnostics, so an empty ``errors`` shows the rule ran.
    """
    assert report["errors"] == []
    assert _findings(report) == []
    assert report["counts"]["errors"] == 0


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
        assert findings[0]["message"].count("`Account`") == 1

    def test_a_projection_write_is_a_database_write(self):
        findings = _findings(
            _domain("ProjectionMix", handlers=(mod.ProjectionMixHandler,)).check(
                traverse=False
            )
        )

        assert len(findings) == 1
        assert "`AccountSummary`" in findings[0]["message"]

    def test_the_message_names_every_element_written(self):
        findings = _findings(
            _domain("SeveralWrites", handlers=(mod.SeveralWritesMixHandler,)).check(
                traverse=False
            )
        )

        assert len(findings) == 1
        assert (
            "adds event-sourced `Account`, `Ledger` and writes "
            "`Customer`, `AccountSummary` to a database" in findings[0]["message"]
        )

    @pytest.mark.parametrize(
        ("handler", "options"),
        [
            (
                mod.MixingProjector,
                {"projector_for": mod.AccountSummary, "aggregates": [mod.Account]},
            ),
            (mod.MixingProcessManager, {}),
        ],
        ids=["projector", "process-manager"],
    )
    def test_projectors_and_process_managers_are_scanned(self, handler, options):
        report = _domain(handler.__name__, others=((handler, options),)).check(
            traverse=False
        )

        findings = _findings(report)
        assert len(findings) == 1
        assert findings[0]["element"] == fqn(handler)

    def test_an_internal_handler_is_skipped(self):
        domain = _domain("InternalHandler")
        domain._register_framework_element(
            mod.InlineMixHandler, internal=True, part_of=mod.Account
        )

        _assert_no_finding(domain.check(traverse=False))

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

        _assert_no_finding(report)

    def test_suppress_checks_silences_it(self):
        domain = _new_domain("Suppressed")
        domain.register(mod.Account, event_sourced=True)
        domain.register(mod.Customer)
        domain.register(mod.AccountOpened, part_of=mod.Account)
        domain.register(mod.OpenAccount, part_of=mod.Account)
        domain.register(
            mod.InlineMixHandler, part_of=mod.Account, suppress_checks=(CODE,)
        )

        _assert_no_finding(domain.check(traverse=False))

    def test_lint_suppressions_silence_it(self):
        domain = _domain("LintSuppressed", handlers=(mod.InlineMixHandler,))
        domain.config["lint"] = {"suppressions": {str(CODE): 1}}

        _assert_no_finding(domain.check(traverse=False))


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

        _assert_no_finding(domain.check(traverse=False))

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

    @pytest.mark.parametrize(
        "event_store",
        [
            {"provider": "message_db", "database_uri": "postgresql://localhost/x"},
            {"provider": "acme.CustomEventStore"},
        ],
        ids=["message-db", "third-party"],
    )
    def test_any_other_provider_commits_on_its_own_connection(self, event_store):
        domain = _domain(
            "OtherStore", handlers=(mod.InlineMixHandler,), event_store=event_store
        )

        assert len(_findings(domain.check(traverse=False))) == 1

    @pytest.mark.parametrize("event_store", [None, "memory"], ids=["none", "string"])
    def test_a_non_table_event_store_skips_the_rule(self, event_store):
        domain = _domain("NoTable", handlers=(mod.InlineMixHandler,))
        domain.config["event_store"] = event_store

        report = domain.check(traverse=False)

        assert _findings(report) == []
        # The IR build finished, so the other rules still report.
        assert report["errors"] == []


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
        assert "subscriber's name" in d["message"]
        assert "idempotent=True" in d["message"]
        assert report["status"] == "fail"

    @pytest.mark.parametrize(
        ("subscriber", "command_processing"),
        [
            (mod.ProcessesNamedDeposit, "sync"),
            (mod.ProcessesDepositSynchronously, "async"),
            (mod.ProcessesDepositSynchronouslyByPosition, "async"),
            (mod.ProcessesDepositWithNone, "sync"),
            (mod.ProcessesDeposit, "SYNC"),
        ],
        ids=[
            "command-local-name",
            "asynchronous-false-keyword",
            "asynchronous-false-positional",
            "asynchronous-none",
            "any-value-other-than-async",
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
            (mod.ProcessesDeposit, None, True),
            (mod.ProcessesDepositWithNone, "async", True),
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
            "default-config-no-argument",
            "async-config-asynchronous-none",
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

        _assert_no_finding(domain.check(traverse=False))

    def test_a_command_processed_twice_is_reported_once(self):
        findings = _findings(
            _domain("Twice", subscribers=(mod.ProcessesDepositTwice,)).check(
                traverse=False
            )
        )

        assert len(findings) == 1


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


def test_the_view_leaves_out_a_repository_of_an_unregistered_class():
    domain = _domain("ViewNonElement", handlers=(mod.NonElementRepositoryHandler,))
    domain.init(traverse=False)
    view = IRBuilder(domain).view

    writes = view.repository_writes(mod.NonElementRepositoryHandler)

    assert [write.element_fqn for write in writes] == [fqn(mod.Account)]
