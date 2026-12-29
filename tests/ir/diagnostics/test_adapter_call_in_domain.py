import pytest

from protean import Aggregate, Domain, ValueObject
from protean.fields import field
from protean.ir.analysis import SourceProvider
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from tests.ir.diagnostics._helpers import (
    _adapter_findings,
    _build_adapter_call_domain,
)
from tests.ir.support import adapter_call_domain
from tests.ir.support.type_namespace import field_namespace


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


class TestAdapterCallInDomain:
    def test_this_rule_catches_what_the_import_rule_misses(self):
        """The positive fixture reaches the adapter by attribute access on ``import protean``.

        INFRA_IMPORT_IN_DOMAIN checks module-level name prefixes and finds no
        top-level ``protean.adapters`` import.
        """
        domain = _build_adapter_call_domain(
            "AdapterUnique",
            {"check_adapter_calls": True, "check_infra_imports": True},
        )
        ir = IRBuilder(domain).build()

        agg_fqn = fqn(adapter_call_domain.AdapterCallOrder)
        codes = {d["code"] for d in ir["diagnostics"] if d.get("element") == agg_fqn}
        assert "ADAPTER_CALL_IN_DOMAIN" in codes
        assert "INFRA_IMPORT_IN_DOMAIN" not in codes

    def test_default_off_emits_nothing_and_parses_no_body(self, monkeypatch):
        """The fixture method calls an adapter."""
        domain = _build_adapter_call_domain("AdapterOff")
        ir = IRBuilder(domain).build()

        assert _adapter_findings(ir) == []

        parsed = []
        monkeypatch.setattr(
            SourceProvider, "_parse", staticmethod(lambda path: parsed.append(path))
        )
        IRBuilder(domain)._diagnose_adapter_calls(ir)

        assert parsed == []

    @pytest.mark.parametrize(
        "silent",
        [
            adapter_call_domain.InjectedReceiverOrder,
            adapter_call_domain.CleanOrder,
            adapter_call_domain.SiblingPrefixOrder,
        ],
        ids=[
            "adapter-on-a-fetched-local-receiver",
            "self-rooted-dao-call-and-non-adapter-call",
            "callee-in-a-sibling-package-with-the-same-prefix",
        ],
    )
    def test_call_that_does_not_resolve_to_an_adapter_is_not_flagged(self, silent):
        """The rule flags only a call that statically resolves into the ``protean.adapters`` package.

        It skips an adapter on a fetched local-variable receiver, because it
        cannot resolve that receiver. It also skips a self-rooted DAO call and a resolved call
        to a non-adapter such as ``protean.utils.fqn``. A callee in
        ``protean.adaptersfoo`` shares the string prefix and is a different
        package.

        ``AdapterCallOrder`` is registered beside each case and must still be
        flagged. An empty result then fails when the rule did not run.
        """
        domain = _build_adapter_call_domain(
            "AdapterSilent",
            {"check_adapter_calls": True},
            elements=(adapter_call_domain.AdapterCallOrder, silent),
        )
        ir = IRBuilder(domain).build()

        flagged = {d["element"] for d in _adapter_findings(ir)}
        assert flagged == {fqn(adapter_call_domain.AdapterCallOrder)}
        assert fqn(silent) not in flagged

    @pytest.mark.parametrize(
        "element",
        [adapter_call_domain.LocalImportOrder, adapter_call_domain.AdapterCallMoney],
        ids=["aggregate-with-function-local-import-alias", "value-object"],
    )
    def test_adapter_call_is_flagged_with_the_adapter_fqn(self, element):
        """The rule flags an adapter call bound by an aliased import inside the method.

        It covers any registered element type, so it flags a value object's
        method the same as an aggregate's.
        """
        domain = _build_adapter_call_domain(
            "AdapterFlagged",
            {"check_adapter_calls": True},
            elements=(element,),
        )
        ir = IRBuilder(domain).build()

        element_fqn = fqn(element)
        findings = [d for d in _adapter_findings(ir) if d["element"] == element_fqn]
        assert len(findings) == 1
        assert "provision" in findings[0]["message"]
        assert "protean.adapters.broker.inline.InlineBroker" in findings[0]["message"]

    def test_multi_site_emits_one_per_call_in_source_order(self):
        domain = _build_adapter_call_domain(
            "AdapterMulti",
            {"check_adapter_calls": True},
            elements=(adapter_call_domain.MultiCallOrder,),
        )
        ir = IRBuilder(domain).build()

        agg_fqn = fqn(adapter_call_domain.MultiCallOrder)
        findings = [d for d in _adapter_findings(ir) if d["element"] == agg_fqn]
        assert len(findings) == 2
        # The fixture calls the inline broker on an earlier line than the Redis
        # broker.
        assert "InlineBroker" in findings[0]["message"]
        assert "RedisBroker" in findings[1]["message"]

    def test_multiple_elements_emit_in_fqn_order(self):
        domain = _build_adapter_call_domain(
            "AdapterFqnOrder",
            {"check_adapter_calls": True},
            elements=(
                adapter_call_domain.MultiCallOrder,
                adapter_call_domain.AdapterCallOrder,
            ),
        )
        ir = IRBuilder(domain).build()

        elements_in_order = [d["element"] for d in _adapter_findings(ir)]
        agg = fqn(adapter_call_domain.AdapterCallOrder)
        multi = fqn(adapter_call_domain.MultiCallOrder)
        # Findings are sorted by element FQN. AdapterCallOrder's one finding
        # comes first, though MultiCallOrder is registered first.
        assert elements_in_order == [agg, multi, multi]

    def test_per_element_suppression_removes_only_that_element(self):
        domain = Domain(name="AdapterSuppress", root_path=".")
        domain.config["lint"] = {"check_adapter_calls": True}
        domain.register(adapter_call_domain.AdapterCallOrderWithSuppressChecks)
        domain.register(adapter_call_domain.MultiCallOrder)
        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        elements = {d["element"] for d in _adapter_findings(ir)}
        assert (
            fqn(adapter_call_domain.AdapterCallOrderWithSuppressChecks) not in elements
        )
        assert fqn(adapter_call_domain.MultiCallOrder) in elements

    def test_suppressions_allow_list_grandfathers_first_n(self):
        domain = _build_adapter_call_domain(
            "AdapterAllowList",
            {
                "check_adapter_calls": True,
                "suppressions": {"ADAPTER_CALL_IN_DOMAIN": 1},
            },
            elements=(
                adapter_call_domain.AdapterCallOrder,
                adapter_call_domain.MultiCallOrder,
            ),
        )
        ir = IRBuilder(domain).build()

        survivors = [d["element"] for d in _adapter_findings(ir)]
        # Findings sort by ``(code, element, ...)``. AdapterCallOrder's one finding
        # sorts first and is grandfathered.
        assert survivors == [fqn(adapter_call_domain.MultiCallOrder)] * 2

    def test_duplicate_fqn_is_scanned_once(self):
        """Two classes in different element buckets share one module and name.

        The ``seen`` guard removes duplicates by FQN, so the rule flags the
        source's adapter call once.
        """
        domain = Domain(name="AdapterDup", root_path=".")
        domain.config["lint"] = {"check_adapter_calls": True}
        module = adapter_call_domain.__name__
        # Both classes map to the source of the real ``AdapterCallOrder``, which
        # calls an adapter.
        vo = type(
            "AdapterCallOrder",
            (ValueObject,),
            {
                "__module__": module,
                **field_namespace(
                    {"amount": (str | None, field(max_length=5, default=None))}
                ),
            },
        )
        agg = type(
            "AdapterCallOrder",
            (Aggregate,),
            {
                "__module__": module,
                **field_namespace(
                    {"name": (str | None, field(max_length=5, default=None))}
                ),
            },
        )
        domain.register(vo)
        domain.register(agg)
        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        dup_fqn = f"{module}.AdapterCallOrder"
        assert [d["element"] for d in _adapter_findings(ir)].count(dup_fqn) == 1

    def test_unresolvable_module_fails_open(self):
        """The rule gets empty facts for an element whose ``__module__`` has no source file."""
        domain = Domain(name="AdapterFailOpen", root_path=".")
        domain.config["lint"] = {"check_adapter_calls": True}
        broken = type(
            "BrokenAdapterVO",
            (ValueObject,),
            {
                "__module__": "os.no_such_sub",
                **field_namespace(
                    {"amount": (str | None, field(max_length=5, default=None))}
                ),
            },
        )
        domain.register(broken)
        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        assert _adapter_findings(ir) == []
        assert isinstance(ir["diagnostics"], list)

    def test_the_rule_runs_through_domain_to_ir(self):
        """The CLI, the hooks and the observatory build the IR through ``Domain.to_ir()``."""
        domain = _build_adapter_call_domain(
            "AdapterToIr", {"check_adapter_calls": True}
        )

        findings = _adapter_findings(domain.to_ir())

        assert [d["element"] for d in findings] == [
            fqn(adapter_call_domain.AdapterCallOrder)
        ]

    def test_emitted_diagnostic_matches_the_frozen_expectation(self):
        domain = _build_adapter_call_domain(
            "AdapterFrozen", {"check_adapter_calls": True}
        )
        ir = IRBuilder(domain).build()

        module = adapter_call_domain.__name__
        callee = "protean.adapters.broker.inline.InlineBroker"
        line = (
            adapter_call_domain.AdapterCallOrder.provision.__code__.co_firstlineno + 1
        )
        rationale = (
            "Domain elements must not depend on concrete infrastructure "
            "adapters; calling into `protean.adapters` from a domain method "
            "couples the domain layer to a specific adapter at runtime and "
            "breaks the ports-and-adapters boundary."
        )
        fix = (
            "Remove the `protean.adapters` call from the domain method. "
            "Depend on domain-layer abstractions and let the adapter be "
            "wired through the domain's provider configuration instead."
        )
        # A change to how the rule finds or words a call site fails this exact
        # comparison.
        assert _adapter_findings(ir) == [
            {
                "code": "ADAPTER_CALL_IN_DOMAIN",
                "category": "bounded_context",
                "element": f"{module}.AdapterCallOrder",
                "level": "warning",
                "message": (
                    f"Domain element `AdapterCallOrder` calls `{callee}` "
                    f"in method `provision` (line {line}), coupling the "
                    f"domain to `protean.adapters`."
                ),
                "rule": {"rationale": rationale, "fix": fix},
                "suggestion": fix,
            }
        ]
