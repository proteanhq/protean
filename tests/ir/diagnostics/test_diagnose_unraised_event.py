import pytest

from protean import Domain
from protean.core.aggregate import BaseAggregate
from protean.fields import String
from protean.ir.analysis import FactCatalog
from protean.ir.builder import IRBuilder
from protean.ir.diagnostics import REGISTRY, DiagnosticCode
from protean.utils import fqn
from tests.ir.diagnostics._helpers import _findings
from tests.ir.support import journal_events as j
from tests.ir.support import unraised_event_domain as m

CODE = DiagnosticCode.UNRAISED_EVENT.value


def _domain(name: str) -> Domain:
    return Domain(name=name, root_path=".")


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


class TestUnraisedEventIsFlagged:
    def test_an_event_no_method_raises_is_flagged(self):
        """``Account.open`` raises ``Opened``, and no method raises ``Closed``."""
        domain = _domain("UnraisedPositive")
        domain.register(m.Account)
        domain.register(m.Opened, part_of=m.Account)
        domain.register(m.Closed, part_of=m.Account)
        domain.init(traverse=False)

        findings = _findings(IRBuilder(domain).build(), CODE)

        assert len(findings) == 1
        d = findings[0]
        assert d["element"] == fqn(m.Closed)
        assert d["level"] == "info"
        assert d["category"] == "handler_completeness"
        assert d["message"] == "Event Closed is raised by no aggregate or entity method"
        assert d["rule"]["rationale"]
        assert d["rule"]["fix"]

    def test_an_analyzed_aggregate_with_no_methods_is_flagged(self):
        """``Note`` has no methods, and the index reaches its source, so the rule checks it.

        The rule fails open only on a class with no index entry, and ``Note`` has one.
        """
        domain = _domain("UnraisedNoMethods")
        domain.register(m.Note)
        domain.register(m.Noted, part_of=m.Note)
        domain.init(traverse=False)

        findings = _findings(IRBuilder(domain).build(), CODE)

        assert [d["element"] for d in findings] == [fqn(m.Noted)]

    def test_a_published_unraised_event_stays_in_scope(self):
        """No method raises the published ``Shipped``.

        ``Order.dispatch`` raises ``Dispatched``.
        """
        # UNHANDLED_EVENT skips published events. This rule checks them, because
        # a method in the domain still has to raise a published event.
        domain = _domain("UnraisedPublished")
        domain.register(m.Order)
        domain.register(m.Dispatched, part_of=m.Order)
        domain.register(m.Shipped, part_of=m.Order, published=True)
        domain.init(traverse=False)

        findings = _findings(IRBuilder(domain).build(), CODE)

        assert [d["element"] for d in findings] == [fqn(m.Shipped)]

    def test_a_constructed_but_unraised_event_is_flagged(self):
        """``Workflow.draft`` constructs ``Drafted`` and never raises it.

        ``Workflow.prepare`` raises ``Prepared``. Without the ``raise_`` guard, the construction would count as a raise and
        clear ``Drafted``. A check per class would see the raise in ``prepare``
        and the construction in ``draft``, and would clear ``Drafted`` as well.
        """
        domain = _domain("UnraisedConstructOnly")
        domain.register(m.Workflow)
        domain.register(m.Prepared, part_of=m.Workflow)
        domain.register(m.Drafted, part_of=m.Workflow)
        domain.init(traverse=False)

        findings = _findings(IRBuilder(domain).build(), CODE)

        assert [d["element"] for d in findings] == [fqn(m.Drafted)]

    def test_an_event_imported_in_a_method_that_does_not_raise_it_is_flagged(
        self,
    ):
        """``Journal.flag`` imports ``Flagged`` in its body and constructs it without ``raise_``.

        The sibling methods import and raise the other three events.
        """
        domain = _domain("UnraisedLocalImportNoRaise")
        domain.register(m.Journal)
        for event in (j.Voided, j.Reversed, j.Archived, j.Flagged):
            domain.register(event, part_of=m.Journal)
        domain.init(traverse=False)

        flag_facts = FactCatalog(domain).element_facts(m.Journal)["flag"]
        findings = _findings(IRBuilder(domain).build(), CODE)

        assert [c.fqn for c in flag_facts.constructions] == [fqn(j.Flagged)]
        assert [d["element"] for d in findings] == [fqn(j.Flagged)]

    def test_it_is_advisory_rather_than_a_warning(self):
        assert REGISTRY[DiagnosticCode.UNRAISED_EVENT].level == "info"


class TestTheRuleStaysSilent:
    def test_the_factory_idiom_raise_is_recognized(self):
        """``user.raise_(Registered(...))`` in a classmethod leaves the receiver role ``UNKNOWN``.

        The rule keys on the ``raise_`` name and the constructed event. A rule
        keyed on the receiver role would flag ``Registered``.
        """
        domain = _domain("UnraisedFactory")
        domain.register(m.User)
        domain.register(m.Registered, part_of=m.User)
        domain.init(traverse=False)

        assert _findings(IRBuilder(domain).build(), CODE) == []

    @pytest.mark.parametrize(
        "event",
        [j.Voided, j.Reversed, j.Archived],
        ids=["absolute", "relative", "aliased"],
    )
    def test_an_event_imported_inside_the_raising_method_is_not_flagged(self, event):
        """``Flagged`` is imported and never raised, so its finding shows that the rule still runs."""
        domain = _domain(f"UnraisedLocalImport{event.__name__}")
        domain.register(m.Journal)
        domain.register(event, part_of=m.Journal)
        domain.register(j.Flagged, part_of=m.Journal)
        domain.init(traverse=False)

        elements = [d["element"] for d in _findings(IRBuilder(domain).build(), CODE)]

        assert elements == [fqn(j.Flagged)]
        assert fqn(event) not in elements

    def test_a_comprehension_reusing_the_imported_name_keeps_the_raise(self):
        """``Journal.tally`` imports ``Tallied``, reuses the name as a comprehension's loop variable, then raises it.

        The loop variable binds only inside the comprehension, so the construction
        inside ``raise_`` resolves to the event.
        """
        domain = _domain("UnraisedLocalImportComprehension")
        domain.register(m.Journal)
        domain.register(j.Tallied, part_of=m.Journal)
        domain.init(traverse=False)

        tally_facts = FactCatalog(domain).element_facts(m.Journal)["tally"]
        elements = [d["element"] for d in _findings(IRBuilder(domain).build(), CODE)]

        assert [c.fqn for c in tally_facts.constructions] == [fqn(j.Tallied)]
        assert tally_facts.constructions[0].field_names == ("journal_id",)
        assert fqn(j.Tallied) not in elements

    def test_an_entity_method_raise_is_recognized(self):
        """``BasketLine.add`` raises ``LineAdded``.

        The aggregate root raises nothing.
        """
        domain = _domain("UnraisedEntity")
        domain.register(m.Basket)
        domain.register(m.BasketLine, part_of=m.Basket)
        domain.register(m.LineAdded, part_of=m.Basket)
        domain.init(traverse=False)

        assert _findings(IRBuilder(domain).build(), CODE) == []

    def test_a_fact_event_is_not_flagged(self):
        domain = _domain("UnraisedFact")
        domain.register(m.Ledger, fact_events=True)
        domain.init(traverse=False)

        assert _findings(IRBuilder(domain).build(), CODE) == []

    def test_an_event_on_an_abstract_aggregate_is_not_flagged(self):
        domain = _domain("UnraisedAbstract")
        domain.register(m.AbstractBase, abstract=True)
        domain.register(m.BaseCreated, part_of=m.AbstractBase)
        domain.init(traverse=False)

        assert _findings(IRBuilder(domain).build(), CODE) == []

    def test_it_fails_open_when_the_cluster_classes_are_unreachable(self):
        domain = _domain("UnraisedFailOpen")
        ghost = type(
            "GhostAggregate", (BaseAggregate,), {"name": String(max_length=50)}
        )
        domain.register(ghost)
        domain.register(m.Vanished, part_of=ghost)
        domain.init(traverse=False)

        assert _findings(IRBuilder(domain).build(), CODE) == []
