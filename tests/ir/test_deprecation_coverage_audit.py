"""Audit that every active framework-API deprecation is detectable.

The registry in ``protean._deprecation`` is the single source of truth for every
active framework-API deprecation. The audit checks two rules of that contract:

- No entry uses ``detection="check"``. The 0.19.0 removals took the last
  ``check`` entries, and ``protean check`` holds no rule for a new one.
- Every ``detection="runtime"`` entry records why ``check`` cannot see it. A
  per-version ``DeprecationWarning`` fires for it.

This audit fails for a new deprecation with no detection, or with no registry
entry at its warn site.
"""

import ast
import importlib
import re
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

import pytest
from pydantic import ConfigDict

from protean import Aggregate, Domain, Event, ProcessManager
from protean._deprecation import (
    _REMOVAL_WARNINGS,
    DEPRECATIONS,
    Deprecation,
)
from protean.cli.test import _check_test_dir, _replace_deprecated_marker_names
from protean.fields import auto, field
from protean.integrations.pytest import adapter_conformance
from protean.ir.builder import IRBuilder
from protean.ir.config import _parse_config
from protean.ir.diagnostics import DiagnosticCode
from protean.ir.generators.protobuf import generate_proto_schema, generate_proto_schemas
from protean.server.reloader import Reloader
from protean.server.supervisor import Supervisor
from protean.testing import get_generic_test_dir
from protean.utils.mixins import handle

# Every test here builds the domains it needs. Skip the autouse ``test_domain``
# fixture so no unrelated default domain is initialized and pushed as the
# ambient context around these checks.
pytestmark = pytest.mark.no_test_domain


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


class TestRegistryCompleteness:
    def test_registry_holds_fifteen_active_deprecations(self) -> None:
        assert len(DEPRECATIONS) == 15

    def test_every_entry_is_well_formed(self) -> None:
        for slug, entry in DEPRECATIONS.items():
            assert entry.slug == slug
            assert entry.name
            assert entry.since
            # A registered removal version must resolve to a warning class.
            assert entry.removal in _REMOVAL_WARNINGS
            assert entry.detection in ("check", "runtime")

    def test_check_entries_have_a_hint_runtime_entries_have_a_reason(self) -> None:
        for entry in DEPRECATIONS.values():
            if entry.detection == "check":
                assert entry.detection_hint, entry.slug
                assert entry.reason is None, entry.slug
            else:
                assert entry.reason, entry.slug
                assert entry.detection_hint is None, entry.slug


class TestDeprecationValidation:
    def test_unknown_removal_version_raises(self) -> None:
        with pytest.raises(ValueError, match="removal version"):
            Deprecation(
                slug="x",
                name="x",
                since="0.1",
                removal="9.9.9",
                detection="runtime",
                reason="r",
            )

    def test_unknown_detection_raises(self) -> None:
        with pytest.raises(ValueError, match="expected 'check' or 'runtime'"):
            Deprecation(
                slug="x", name="x", since="0.1", removal="1.0.0", detection="maybe"
            )

    def test_check_entry_without_hint_raises(self) -> None:
        with pytest.raises(ValueError, match="detection_hint"):
            Deprecation(
                slug="x", name="x", since="0.1", removal="1.0.0", detection="check"
            )

    def test_check_entry_without_code_raises(self) -> None:
        with pytest.raises(ValueError, match="check_code"):
            Deprecation(
                slug="x",
                name="x",
                since="0.1",
                removal="1.0.0",
                detection="check",
                detection_hint="hint",
            )

    def test_check_entry_with_reason_raises(self) -> None:
        with pytest.raises(ValueError, match="runtime `reason`"):
            Deprecation(
                slug="x",
                name="x",
                since="0.1",
                removal="1.0.0",
                detection="check",
                detection_hint="hint",
                check_code="DEPRECATED_X",
                reason="should not be here",
            )

    def test_runtime_entry_without_reason_raises(self) -> None:
        with pytest.raises(ValueError, match="reason"):
            Deprecation(
                slug="x", name="x", since="0.1", removal="1.0.0", detection="runtime"
            )

    def test_runtime_entry_with_static_hint_raises(self) -> None:
        with pytest.raises(ValueError, match="detection_hint/check_code"):
            Deprecation(
                slug="x",
                name="x",
                since="0.1",
                removal="1.0.0",
                detection="runtime",
                reason="r",
                detection_hint="hint",
            )


def _refers_to(target: ast.expr, name: str) -> bool:
    return (isinstance(target, ast.Name) and target.id == name) or (
        isinstance(target, ast.Attribute) and target.attr == name
    )


class TestRegistryIsTheOnlyWarnPath:
    """A framework-API deprecation cannot warn without a registry entry.

    Every warn site routes through ``warn_from_registry`` or
    ``deprecated_from_registry``, which read the entry. The rest of this audit
    enumerates only ``DEPRECATIONS``, so a later
    ``warn_deprecated("--foo", removal="1.0.0")`` would warn and stay invisible to
    it. This source scan fails when any ``src/protean`` module calls the low-level
    ``warn_deprecated`` or ``@deprecated`` primitive directly, outside the
    allowlisted user-declared-event site.
    """

    # ``core/aggregate.py`` warns for a user-declared deprecated event, whose
    # ``removal`` comes from the user's event meta and not the framework
    # registry. It uses the low-level primitive for that reason, and the audit
    # exempts it because it is not a framework-API deprecation.
    _ALLOWLIST = frozenset({"core/aggregate.py"})

    @staticmethod
    def _uses_bare_primitive(tree: ast.AST) -> bool:
        """Return whether ``tree`` calls ``warn_deprecated`` or applies ``@deprecated``.

        The match covers a bare name (``warn_deprecated(...)``) and attribute
        access (``protean._deprecation.warn_deprecated(...)``). The source-tree
        scan below and ``TestBarePrimitiveMatchForms`` both call this method.
        """
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _refers_to(node.func, "warn_deprecated"):
                return True
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                _refers_to(dec.func if isinstance(dec, ast.Call) else dec, "deprecated")
                for dec in node.decorator_list
            ):
                return True
        return False

    @classmethod
    def _bare_primitive_sites(cls) -> set[str]:
        import protean

        root = Path(protean.__file__).parent
        sites: set[str] = set()
        for path in sorted(root.rglob("*.py")):
            # ``_deprecation.py`` defines the primitives and the registry
            # wrappers that call them.
            if path.name == "_deprecation.py":
                continue
            rel = path.relative_to(root).as_posix()
            tree = ast.parse(path.read_text(encoding="utf-8"))
            if cls._uses_bare_primitive(tree):
                sites.add(rel)
        return sites

    def test_no_framework_site_bypasses_the_registry(self) -> None:
        offenders = self._bare_primitive_sites() - self._ALLOWLIST
        assert not offenders, (
            "These modules call the low-level warn_deprecated/@deprecated "
            "primitives directly instead of routing through the registry "
            f"(warn_from_registry / deprecated_from_registry): {sorted(offenders)}. "
            "A framework-API deprecation must have a DEPRECATIONS entry."
        )

    def test_allowlisted_site_still_exists(self) -> None:
        # The audit skips every allowlisted path, so a stale entry would hide a
        # later framework bypass. This test fails until the stale entry is removed.
        assert self._bare_primitive_sites() >= self._ALLOWLIST, (
            "Allowlisted bare-primitive site(s) no longer present; trim "
            f"TestRegistryIsTheOnlyWarnPath._ALLOWLIST: {sorted(self._ALLOWLIST)}."
        )


class TestBarePrimitiveMatchForms:
    """The AST match catches a bypass spelled with a bare name or with attribute access such as ``protean._deprecation.foo``, whether or not a real site uses that spelling."""

    @staticmethod
    def _matches(src: str) -> bool:
        return TestRegistryIsTheOnlyWarnPath._uses_bare_primitive(ast.parse(src))

    def test_bare_name_call_is_flagged(self) -> None:
        assert self._matches("warn_deprecated('x', removal='1.0.0')\n")

    def test_attribute_access_call_is_flagged(self) -> None:
        assert self._matches(
            "import protean._deprecation\n"
            "protean._deprecation.warn_deprecated('x', removal='1.0.0')\n"
        )

    def test_bare_name_decorator_is_flagged(self) -> None:
        assert self._matches("@deprecated\ndef foo(): ...\n")

    def test_attribute_access_decorator_is_flagged(self) -> None:
        assert self._matches("@protean._deprecation.deprecated\ndef foo(): ...\n")

    def test_unrelated_call_is_not_flagged(self) -> None:
        assert not self._matches("warn('x')\nprotean.other.thing()\n")


class TestCheckArm:
    def test_no_entry_uses_check_detection(self) -> None:
        assert DEPRECATIONS
        assert [s for s, e in DEPRECATIONS.items() if e.detection == "check"] == []


class Thing(Aggregate):
    name: str | None = field(max_length=50, default=None)


def _runtime_arm_update_domain() -> Domain:
    domain = Domain(name="RuntimeArmUpdate")
    domain.register(Thing)

    domain.init(traverse=False)
    return domain


def _trigger_dao_update() -> None:
    domain = _runtime_arm_update_domain()
    try:
        with domain.domain_context():
            dao = domain.repository_for(Thing)._dao
            thing = dao.create(name="before")
            dao.update(thing, name="after")
    finally:
        domain.close()


def _trigger_queryset_update() -> None:
    domain = _runtime_arm_update_domain()
    try:
        with domain.domain_context():
            dao = domain.repository_for(Thing)._dao
            dao.create(name="before")
            dao.query.filter(name="before").update(name="after")
    finally:
        domain.close()


def _trigger_supervisor_debug() -> None:
    Supervisor(domain_path="d", num_workers=1, debug=True)


def _trigger_reloader_debug() -> None:
    Reloader(domain_path="d", debug=True)


class SequencedOrder(Aggregate):
    order_id: str = auto(identifier=True)


class SequencedOrderPlaced(Event, part_of=SequencedOrder):
    order_id: str | None = None


class SequencedOrderPM(
    ProcessManager,
    stream_categories=["pm_sequential_by::order"],
    sequential_by=1,
):
    order_id: str = auto(identifier=True)

    @handle(SequencedOrderPlaced, start=True, correlate="order_id")
    def on_placed(self, event):
        pass


def _trigger_pm_sequential_by_non_boolean() -> None:
    domain = Domain(name="PMSequentialBy", root_path=".")
    try:
        domain.register(SequencedOrder)
        domain.register(SequencedOrderPlaced)
        domain.register(SequencedOrderPM)

        domain.init(traverse=False)
    finally:
        domain.close()


def _trigger_adapter_conformance_plugin() -> None:
    importlib.reload(adapter_conformance)


def _trigger_test_adapter_marker_capabilities() -> None:
    _replace_deprecated_marker_names("database", "basic_storage")


def _trigger_test_adapter_test_dir() -> None:
    _check_test_dir("database", "tests/conformance/database")


def _trigger_generate_proto_schemas() -> None:
    generate_proto_schemas({})


def _trigger_generate_proto_schema_standalone() -> None:
    generate_proto_schema({"name": "E", "fields": {}})


def _trigger_min_versions_before_removal() -> None:
    _parse_config(
        {"compatibility": {"deprecation": {"min_versions_before_removal": 3}}}
    )


def _init_closed_domain(config: dict[str, Any]) -> None:
    domain = Domain(name="OutboxSwitch", root_path=".", config=config)
    try:
        domain.init(traverse=False)
    finally:
        domain.close()


def _trigger_enable_outbox_setting() -> None:
    _init_closed_domain(
        {
            "enable_outbox": True,
            "outbox": {"external_brokers": ["partner"]},
            "brokers": {"partner": {"provider": "inline"}},
        }
    )


def _trigger_stream_default_turns_on_outbox() -> None:
    _init_closed_domain({"server": {"default_subscription_type": "stream"}})


def _trigger_pydantic_validators_and_config() -> None:
    class LowerCased(Aggregate):
        name: str | None = field(max_length=50, default=None)

        model_config = ConfigDict(str_to_lower=True)


# Map each runtime deprecation's slug to a callable that exercises its deprecated
# path. The completeness test below compares these keys with the registry's
# runtime entries, so a runtime entry with no trigger, or a trigger with no
# entry, fails the audit.
_RUNTIME_TRIGGERS: dict[str, Callable[[], None]] = {
    "dao_update": _trigger_dao_update,
    "queryset_update": _trigger_queryset_update,
    "supervisor_debug": _trigger_supervisor_debug,
    "reloader_debug": _trigger_reloader_debug,
    "pm_sequential_by_non_boolean": _trigger_pm_sequential_by_non_boolean,
    "adapter_conformance_plugin": _trigger_adapter_conformance_plugin,
    "get_generic_test_dir": get_generic_test_dir,
    "test_adapter_marker_capabilities": _trigger_test_adapter_marker_capabilities,
    "test_adapter_test_dir": _trigger_test_adapter_test_dir,
    "generate_proto_schemas": _trigger_generate_proto_schemas,
    "generate_proto_schema_standalone": _trigger_generate_proto_schema_standalone,
    "min_versions_before_removal": _trigger_min_versions_before_removal,
    "pydantic_validators_and_config": _trigger_pydantic_validators_and_config,
    "enable_outbox_setting": _trigger_enable_outbox_setting,
    "stream_default_turns_on_outbox": _trigger_stream_default_turns_on_outbox,
}


# Like the check arm, these tests read the registry. They reconcile the trigger
# map against it, then run every runtime entry and take the expected warning
# class and removal version from the entry itself.
class TestRuntimeArm:
    def test_every_runtime_entry_has_a_trigger(self) -> None:
        runtime = {slug for slug, e in DEPRECATIONS.items() if e.detection == "runtime"}
        assert runtime == set(_RUNTIME_TRIGGERS), (
            "Every runtime deprecation needs a trigger proving its warning fires. "
            f"Registry-only (no trigger): {runtime - set(_RUNTIME_TRIGGERS)}; "
            f"trigger-only (no entry): {set(_RUNTIME_TRIGGERS) - runtime}."
        )

    @pytest.mark.parametrize("slug", list(_RUNTIME_TRIGGERS))
    def test_runtime_entry_fires_its_per_version_warning(self, slug: str) -> None:
        entry = DEPRECATIONS[slug]
        expected = _REMOVAL_WARNINGS[entry.removal]
        with pytest.warns(expected, match=rf"v{re.escape(entry.removal)}"):
            _RUNTIME_TRIGGERS[slug]()


type Tag = Annotated[str, field(max_length=10)]


class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)
    tags: list[Tag] = field(default_factory=list)


class TestNoFalsePositives:
    """The deprecation rules stay silent on code that uses no deprecated API."""

    def test_clean_domain_emits_no_new_deprecation_codes(self) -> None:
        domain = Domain(name="CleanDomain", root_path=".")
        try:
            domain.register(Order)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            codes = {d["code"] for d in ir["diagnostics"]}
            assert "DEPRECATED_FIELD" not in codes
        finally:
            domain.close()


class OrderWithSuppressChecks(
    Aggregate,
    suppress_checks=("DEPRECATED_OPTION", "DEPRECATED_IMPORT"),
):
    name: str | None = field(max_length=50, default=None)


class TestRemovedDeprecationCodes:
    """The codes for the deprecations removed in 0.19.0 are gone from the registry."""

    @pytest.mark.parametrize("code", ["DEPRECATED_IMPORT", "DEPRECATED_OPTION"])
    def test_code_is_not_a_diagnostic_code(self, code: str) -> None:
        assert "DEPRECATED_FIELD" in DiagnosticCode.__members__
        assert code not in DiagnosticCode.__members__

    def test_suppressions_naming_the_removed_codes_still_build(self) -> None:
        domain = Domain(name="StaleSuppressions", root_path=".")
        try:
            domain.config["lint"] = {
                "suppressions": {"DEPRECATED_IMPORT": 1, "DEPRECATED_OPTION": 2}
            }

            domain.register(OrderWithSuppressChecks)

            domain.init(traverse=False)
            ir = IRBuilder(domain).build()

            assert OrderWithSuppressChecks.meta_.suppress_checks == (
                "DEPRECATED_OPTION",
                "DEPRECATED_IMPORT",
            )
            codes = {d["code"] for d in ir["diagnostics"]}
            assert codes
            assert not codes & {"DEPRECATED_IMPORT", "DEPRECATED_OPTION"}
        finally:
            domain.close()
