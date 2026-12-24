"""Test the rule behind the decision that a handler method persists or calls out, never both (ADR-0031)."""

import importlib.util
import inspect
import sys

import pytest

from protean import Domain
from protean.ir.builder import IRBuilder
from protean.ir.diagnostics import REGISTRY, DiagnosticCode
from protean.utils import fqn
from tests.ir.diagnostics._helpers import _build_handler_io_domain, _findings
from tests.ir.support import handler_io_domain

CODE = DiagnosticCode.HANDLER_PERSISTS_AND_CALLS_OUT


@pytest.fixture(autouse=True)
def _close_domains_built_in_this_module():
    """Close every ``Domain`` this module's tests build, so later tests can reuse the shared classes."""
    created = []
    original_init = Domain.__init__

    def tracking_init(self, *args, **kwargs):
        created.append(self)
        original_init(self, *args, **kwargs)

    Domain.__init__ = tracking_init
    try:
        yield
    finally:
        Domain.__init__ = original_init
        for domain in created:
            domain.close()


class TestHandlerPersistsAndCallsOut:
    def test_a_method_doing_both_is_flagged(self):
        domain = _build_handler_io_domain(
            "IoBoth", handler_io_domain.PersistsAndCallsOut
        )
        ir = IRBuilder(domain).build()

        findings = _findings(ir, CODE)
        assert len(findings) == 1
        d = findings[0]
        assert d["element"] == fqn(handler_io_domain.PersistsAndCallsOut)
        assert d["level"] == "info"
        assert d["category"] == "persistence"
        assert "persists_and_calls_out" in d["message"]
        assert "httpx.post" in d["message"]
        assert d["rule"]["rationale"]
        assert d["rule"]["fix"]

    def test_it_is_advisory_rather_than_a_warning(self):
        """Developers would silence a warning on code that the docs recommend."""
        assert REGISTRY[CODE].level == "info"

    @pytest.mark.parametrize(
        ("handler", "callee"),
        [
            (handler_io_domain.PersistsThenCallsOutOnOneLine, "httpx.post"),
            (handler_io_domain.PersistsThenReachesAnUnambiguousName, "urlopen"),
        ],
        ids=["persist-and-call-on-one-line", "unambiguous-io-name"],
    )
    def test_a_call_after_a_persist_is_flagged(self, handler, callee):
        """The rule follows the order of the statements, so a call after a persist on one line is flagged.

        `urllib.request.urlopen` is in `UNAMBIGUOUS_IO_NAMES` and resolves from
        its module, so it counts without the module and verb check. This case
        runs it through real source as well as the predicate unit test.
        """
        domain = _build_handler_io_domain(f"Io{handler.__name__}", handler)

        findings = _findings(IRBuilder(domain).build(), CODE)
        assert len(findings) == 1
        assert callee in findings[0]["message"]

    def test_a_process_manager_method_is_flagged_too(self):
        """In `process_manager.py`, the loop that dispatches to a process manager wraps each method in its own Unit of Work.

        A process manager method therefore has the same hazard as an event
        handler. In the persist-or-call-out decision (ADR-0031), the maintainer
        deferred failure isolation between sibling methods of a process manager.
        The deferred question is about state transitions and is separate from
        this hazard.
        """
        domain = _build_handler_io_domain("IoPm", handler_io_domain.IoFulfillmentPM)
        ir = IRBuilder(domain).build()

        findings = _findings(ir, CODE)
        assert len(findings) == 1
        assert findings[0]["element"] == fqn(handler_io_domain.IoFulfillmentPM)
        assert "on_placed" in findings[0]["message"]

    def test_the_fix_names_the_process_manager_alternative(self):
        """The generic fix does not suit a process manager.

        When an author splits a process manager method in two, the process
        manager records two transitions for one intended change.
        """
        assert "process manager" in REGISTRY[CODE].fix


class TestTheRuleStaysSilent:
    @pytest.mark.parametrize(
        "handler",
        [
            handler_io_domain.OnlyCallsOut,
            handler_io_domain.OnlyPersists,
            handler_io_domain.CallsOutBeforePersisting,
            handler_io_domain.SplitAcrossSiblings,
            handler_io_domain.BuildsAUrlOnly,
            handler_io_domain.BuildsAClientOnly,
            handler_io_domain.AliasedCallOut,
        ],
        ids=[
            "only-calls-out",
            "only-persists",
            "call-before-the-first-persist",
            "persist-and-call-split-across-sibling-methods",
            "pure-string-helper-from-an-io-module",
            "client-constructor-from-an-io-module",
            "unresolvable-call-through-a-local-alias",
        ],
    )
    def test_a_handler_without_the_hazard_is_not_flagged(self, handler):
        """The rule stays silent on a method that only persists or only calls out, and in these cases.

        - A call before the first persist runs outside the transaction, which
          opens at the first repository access.
        - One sibling method persists and another calls out. Developers write
          this split under the persist-or-call-out decision (ADR-0031). The rule
          suggests the same split as its fix.
        - `urllib.parse.urlencode` comes from an I/O module and does no I/O. The
          rule flags a call only when its name reads as a request.
        - `httpx.Client()` builds a client and sends nothing.
        - A call through a local alias does not resolve. The rule reports
          nothing, so its result stays reproducible.
        """
        domain = _build_handler_io_domain(f"Io{handler.__name__}", handler)

        assert _findings(IRBuilder(domain).build(), CODE) == []


class TestTheRuleFollowsTheRunsOfAMethod:
    @pytest.mark.parametrize(
        "handler",
        [
            handler_io_domain.PersistsInIfCallsOutInElse,
            handler_io_domain.PersistsInIfCallsOutInElif,
            handler_io_domain.PersistsAndCallsOutInSeparateCases,
            handler_io_domain.PersistsAndReturnsBeforeTheCall,
            handler_io_domain.PersistsAndRaisesBeforeTheCall,
            handler_io_domain.CallsOutInTryPersistsInFinally,
            handler_io_domain.LoopPersistsAndReturnsBeforeTheCall,
            handler_io_domain.LoopCallsOutPersistsAndBreaks,
            handler_io_domain.CallsOutTwiceBeforePersisting,
            handler_io_domain.PersistsAndRaisesUnderAnotherContextManager,
            handler_io_domain.PersistsWhatTheCallReturns,
        ],
        ids=lambda handler: handler.__name__,
    )
    def test_a_call_that_no_run_reaches_after_a_persist_is_not_flagged(self, handler):
        domain = _build_handler_io_domain(f"Io{handler.__name__}", handler)

        assert _findings(IRBuilder(domain).build(), CODE) == []

    @pytest.mark.parametrize(
        "handler",
        [
            handler_io_domain.PersistsThenCallsOut,
            handler_io_domain.PersistsInIfThenCallsOut,
            handler_io_domain.PersistsCallsOutThenRaises,
            handler_io_domain.PersistsInTryCallsOutInExcept,
            handler_io_domain.LoopCallsOutThenPersists,
            handler_io_domain.PersistsAndReturnsInTryCallsOutInFinally,
            handler_io_domain.PersistsAndCallsOutUnderOppositeTests,
            handler_io_domain.ReadsARepositoryInTheCallArguments,
            handler_io_domain.CallsOutForEachItemOfARepository,
            handler_io_domain.PersistsAndRaisesUnderSuppress,
            handler_io_domain.LoopPersistsInIfCallsOutInElse,
        ],
        ids=lambda handler: handler.__name__,
    )
    def test_a_call_that_one_run_reaches_after_a_persist_is_flagged(self, handler):
        domain = _build_handler_io_domain(f"Io{handler.__name__}", handler)

        findings = _findings(IRBuilder(domain).build(), CODE)
        assert [finding["element"] for finding in findings] == [fqn(handler)]
        assert "`on_placed`" in findings[0]["message"]
        assert "`httpx.post`" in findings[0]["message"]

    @pytest.mark.parametrize(
        ("handler", "callee"),
        [
            (handler_io_domain.CallsOutBeforeAndAfterPersisting, "httpx.post"),
            (handler_io_domain.CallsOutTwiceAfterPersisting, "httpx.get"),
        ],
        ids=lambda value: getattr(value, "__name__", value),
    )
    def test_the_message_names_the_first_call_after_the_persist(self, handler, callee):
        domain = _build_handler_io_domain(f"Io{handler.__name__}", handler)
        lines, start = inspect.getsourcelines(handler)
        [offset] = [i for i, line in enumerate(lines) if f"{callee}(" in line]

        findings = _findings(IRBuilder(domain).build(), CODE)
        assert len(findings) == 1
        assert f"`{callee}` (line {start + offset})" in findings[0]["message"]

    def test_the_construction_of_a_domain_element_is_not_a_call_out(self):
        domain = _build_handler_io_domain(
            "IoEventNamedPublish",
            handler_io_domain.publish,
            handler_io_domain.PersistsThenBuildsAnEventNamedPublish,
        )

        assert _findings(IRBuilder(domain).build(), CODE) == []

    @pytest.mark.parametrize(
        "statement",
        [
            "if event.order_id == '0':\n            pass\n"
            + "".join(
                f"        elif event.order_id == '{i}':\n            pass\n"
                for i in range(1, 300)
            ),
            "total = " + " + ".join(["1"] * 300),
            "text = event.order_id" + ".strip()" * 300,
        ],
        ids=["elif-chain", "sum", "call-chain"],
    )
    def test_a_long_flat_statement_does_not_hide_the_call(
        self, statement, tmp_path, monkeypatch
    ):
        name = "io_long_statement_module"
        source = tmp_path / f"{name}.py"
        source.write_text(
            "import httpx\n"
            "from protean import EventHandler, handle\n"
            "from protean.utils.globals import current_domain\n"
            "from tests.ir.support.handler_io_domain import IoOrder, IoPlaced\n\n\n"
            "class LongStatement(EventHandler, part_of=IoOrder):\n"
            "    @handle(IoPlaced)\n"
            "    def on_placed(self, event):\n"
            "        current_domain.repository_for(IoOrder).add(IoOrder())\n"
            f"        {statement}\n"
            "        httpx.post('https://partner.example')\n",
            encoding="utf-8",
        )
        spec = importlib.util.spec_from_file_location(name, source)
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, module)
        spec.loader.exec_module(module)
        domain = _build_handler_io_domain("IoLongStatement", module.LongStatement)

        findings = _findings(IRBuilder(domain).build(), CODE)
        assert len(findings) == 1
        assert "`httpx.post`" in findings[0]["message"]


class TestSuppression:
    def test_suppress_checks_silences_it_on_that_handler(self):
        """The rule has no suppression code of its own and inherits it from `_apply_suppressions`."""
        domain = _build_handler_io_domain(
            "IoSuppressed", handler_io_domain.PersistsAndCallsOut
        )
        handler = handler_io_domain.PersistsAndCallsOut
        original = handler.meta_.suppress_checks
        handler.meta_.suppress_checks = (CODE.value,)
        try:
            findings = _findings(IRBuilder(domain).build(), CODE)
        finally:
            handler.meta_.suppress_checks = original

        assert findings == []
