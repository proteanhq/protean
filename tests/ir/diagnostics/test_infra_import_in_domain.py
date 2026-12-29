import importlib.util
import shutil
from pathlib import Path

import pytest

from protean import Aggregate, Domain, ValueObject
from protean.fields import field
from protean.ir.analysis import SourceProvider
from protean.ir.builder import IRBuilder
from protean.utils import fqn
from tests.ir.diagnostics._helpers import (
    _build_infra_domain,
    _infra_findings,
)
from tests.ir.support import (
    infra_from_import_domain,
    infra_guarded_domain,
    infra_import_domain,
)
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


class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)


class TestInfraImportInDomain:
    def test_default_off_emits_nothing_and_parses_no_file(self, monkeypatch):
        """The module imports from ``protean.adapters``, and the rule still emits nothing."""
        domain = _build_infra_domain("InfraOff")
        ir = IRBuilder(domain).build()

        assert _infra_findings(ir) == []

        parsed = []
        monkeypatch.setattr(
            SourceProvider, "_parse", staticmethod(lambda path: parsed.append(path))
        )
        IRBuilder(domain)._diagnose_infra_imports(ir)

        assert parsed == []

    def test_clean_domain_with_flag_on_is_not_flagged(self):
        """This test module imports from ``protean`` and never from ``protean.adapters``."""
        domain = Domain(name="CleanInfra", root_path=".")
        try:
            domain.config["lint"] = {"check_infra_imports": True}

            domain.register(Order)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert _infra_findings(ir) == []
        finally:
            domain.close()

    def test_per_element_suppression_removes_only_that_element(self):
        domain = _build_infra_domain(
            "InfraSuppress",
            {"check_infra_imports": True},
            order=infra_import_domain.InfraOrderWithSuppressChecks,
        )
        ir = IRBuilder(domain).build()

        elements = [d["element"] for d in _infra_findings(ir)]
        assert fqn(infra_import_domain.InfraOrderWithSuppressChecks) not in elements
        # Money is in the same module and keeps its finding.
        assert fqn(infra_import_domain.Money) in elements

    def test_suppressions_allow_list_grandfathers_first_n(self):
        domain = _build_infra_domain(
            "InfraAllowList",
            {
                "check_infra_imports": True,
                "suppressions": {"INFRA_IMPORT_IN_DOMAIN": 1},
            },
        )
        ir = IRBuilder(domain).build()

        survivors = [d["element"] for d in _infra_findings(ir)]
        assert len(survivors) == 1
        all_elements = sorted(
            [
                fqn(infra_import_domain.InfraOrder),
                fqn(infra_import_domain.Money),
            ]
        )
        # The allow list exempts the first finding in (code, element, ...) order.
        assert survivors == all_elements[1:]

    def test_non_cluster_element_is_scanned(self):
        """A repository belongs to no aggregate cluster, and the rule scans every registered domain element."""
        domain = _build_infra_domain("InfraRepo", {"check_infra_imports": True})
        domain.register(infra_import_domain.InfraOrderRepository)
        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        elements = [d["element"] for d in _infra_findings(ir)]
        assert fqn(infra_import_domain.InfraOrderRepository) in elements

    def test_from_import_alias_form_is_detected(self):
        """The rule reads the imported names as well as ``ImportFrom.module``, so it catches ``from protean import adapters``."""
        domain = Domain(name="InfraFromForm", root_path=".")
        domain.config["lint"] = {"check_infra_imports": True}
        domain.register(infra_from_import_domain.FromFormOrder)
        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        elements = [d["element"] for d in _infra_findings(ir)]
        assert fqn(infra_from_import_domain.FromFormOrder) in elements

    def test_guarded_and_lazy_imports_are_not_flagged(self):
        """An adapter import under ``TYPE_CHECKING`` or inside a method body adds no runtime coupling at module level.

        Both are the usual ways to avoid that coupling.
        """
        domain = Domain(name="InfraGuarded", root_path=".")
        domain.config["lint"] = {"check_infra_imports": True}
        domain.register(infra_guarded_domain.GuardedOrder)
        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        assert _infra_findings(ir) == []

    @pytest.mark.parametrize(
        "module_name",
        ["os.no_such_sub", ""],
        ids=["parent-is-not-a-package", "empty-module-name"],
    )
    def test_element_with_no_source_file_is_skipped(self, module_name):
        """``find_spec`` raises for ``os.no_such_sub``, because ``os`` has no ``__path__``.

        The rule skips an empty module name before any lookup. The broken
        element sorts before ``InfraOrder``, so the rule and the rules after it
        must keep going past it to report ``InfraOrder``.
        """
        domain = Domain(name="InfraNoSource", root_path=".")
        domain.config["lint"] = {"check_infra_imports": True}
        broken = type(
            "BrokenModuleVO",
            (ValueObject,),
            {
                "__module__": module_name,
                **field_namespace(
                    {"amount": (str | None, field(max_length=5, default=None))}
                ),
            },
        )
        domain.register(broken)
        domain.register(infra_import_domain.Money)
        domain.register(infra_import_domain.InfraOrder)
        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        assert fqn(broken) < fqn(infra_import_domain.InfraOrder)
        assert sorted(d["element"] for d in _infra_findings(ir)) == sorted(
            [fqn(infra_import_domain.InfraOrder), fqn(infra_import_domain.Money)]
        )
        assert any(
            d["code"] == "AGGREGATE_NO_INVARIANTS"
            and d["element"] == fqn(infra_import_domain.InfraOrder)
            for d in ir["diagnostics"]
        )

    def test_unparseable_source_fails_open(self, tmp_path, monkeypatch):
        """The test loads a module that imports ``protean.adapters`` and then overwrites its file with invalid source.

        A parse of the original source would flag the module. The rule scans the
        domain's package from the same directory, so it parses the broken file
        there too and skips it.
        """
        module_name = "infra_unparseable_module"
        source = tmp_path / f"{module_name}.py"
        template = Path(__file__).parents[1] / "support" / "infra_unparseable_source.py"
        shutil.copyfile(template, source)
        monkeypatch.syspath_prepend(str(tmp_path))
        # The module loads from its file and stays out of sys.modules, so no
        # other test sees it.
        spec = importlib.util.spec_from_file_location(module_name, source)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        source.write_text("def broken(:\n")

        domain = Domain(name="InfraUnparseable", root_path=str(tmp_path))
        domain.config["lint"] = {"check_infra_imports": True}
        domain.register(module.UnparseableOrder)
        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        assert _infra_findings(ir) == []

    def test_duplicate_fqn_is_scanned_once(self):
        """Two classes share a module and a name in different element buckets.

        The ``seen`` guard dedupes by FQN, so the rule flags that FQN once.
        """
        domain = Domain(name="InfraDup", root_path=".")
        domain.config["lint"] = {"check_infra_imports": True}
        module = infra_import_domain.__name__
        vo = type(
            "DupElement",
            (ValueObject,),
            {
                "__module__": module,
                **field_namespace(
                    {"amount": (str | None, field(max_length=5, default=None))}
                ),
            },
        )
        agg = type(
            "DupElement",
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

        dup_fqn = f"{module}.DupElement"
        assert [d["element"] for d in _infra_findings(ir)].count(dup_fqn) == 1

    def test_the_rule_runs_through_domain_to_ir(self):
        """The CLI, the hooks and the observatory build the IR through ``Domain.to_ir()``."""
        domain = _build_infra_domain("InfraToIr", {"check_infra_imports": True})

        findings = _infra_findings(domain.to_ir())

        assert sorted(d["element"] for d in findings) == sorted(
            [
                fqn(infra_import_domain.InfraOrder),
                fqn(infra_import_domain.Money),
            ]
        )

    def test_emitted_diagnostics_match_the_frozen_expectation(self):
        """The expectation pins the codes, elements, order, levels, messages and rule text verbatim.

        If a later change alters how the rule locates, parses or caches source,
        this test fails.
        """
        domain = _build_infra_domain("InfraFrozen", {"check_infra_imports": True})
        ir = IRBuilder(domain).build()

        module = infra_import_domain.__name__
        rationale = (
            "Domain elements must not depend on concrete infrastructure "
            "adapters; importing from `protean.adapters` couples the domain "
            "layer to a specific adapter and breaks the ports-and-adapters "
            "boundary."
        )
        fix = (
            "Remove the `protean.adapters` import from the domain module. "
            "Depend on domain-layer abstractions and let the adapter be wired "
            "through the domain's provider configuration instead."
        )
        assert _infra_findings(ir) == [
            {
                "code": "INFRA_IMPORT_IN_DOMAIN",
                "category": "bounded_context",
                "element": f"{module}.InfraOrder",
                "level": "warning",
                "message": (
                    f"Domain element `InfraOrder` (module `{module}`) "
                    "imports from `protean.adapters`."
                ),
                "rule": {"rationale": rationale, "fix": fix},
                "suggestion": fix,
            },
            {
                "code": "INFRA_IMPORT_IN_DOMAIN",
                "category": "bounded_context",
                "element": f"{module}.Money",
                "level": "warning",
                "message": (
                    f"Domain element `Money` (module `{module}`) "
                    "imports from `protean.adapters`."
                ),
                "rule": {"rationale": rationale, "fix": fix},
                "suggestion": fix,
            },
        ]
