from __future__ import annotations

import re

from protean.ir.diagnostics import REGISTRY, DiagnosticCode
from protean.ir.generators import agents
from protean.ir.generators.agents import generate_agents_md

_CODE_ANCHOR = re.compile(r"\(`([A-Z_]+)`\)")


def _error_codes() -> set[str]:
    return {code.value for code, meta in REGISTRY.items() if meta.level == "error"}


def test_one_constraint_per_error_level_code():
    expected = _error_codes()
    # An empty expected set would make the equality below pass vacuously.
    assert expected, "expected at least one error-level diagnostic code"

    out = generate_agents_md(version="9.9.9")
    rendered = set(_CODE_ANCHOR.findall(out))

    assert rendered == expected


def test_advisory_codes_are_excluded():
    out = generate_agents_md(version="9.9.9")

    info_meta = REGISTRY[DiagnosticCode.AGGREGATE_NOT_NOUN]
    warning_meta = REGISTRY[DiagnosticCode.ADAPTER_CALL_IN_DOMAIN]
    assert info_meta.level == "info"
    assert warning_meta.level == "warning"

    assert DiagnosticCode.AGGREGATE_NOT_NOUN.value not in out
    assert DiagnosticCode.ADAPTER_CALL_IN_DOMAIN.value not in out
    # If a later change makes either code error-level, the coupling test above
    # fails.
    assert info_meta.meaning not in out
    assert warning_meta.meaning not in out


def test_rule_renders_meaning_rationale_and_fix_verbatim():
    out = generate_agents_md(version="9.9.9")

    # The expected text is written by hand. A change to the rule template then
    # fails here, even if a derived expectation would change with it.
    expected = (
        "- **Do not** write code that causes this error: The event store is "
        "used before the domain is initialized. The event store is wired during "
        "`domain.init()`; using it before then leaves the store unset. To "
        "comply: Call `domain.init()` before using the event store. "
        "(`CONFIG_EVENT_STORE_NOT_INITIALIZED`)"
    )
    assert expected in out


def test_every_rule_carries_its_registry_meaning_rationale_and_fix():
    out = generate_agents_md(version="9.9.9")

    checked = 0
    for code, meta in REGISTRY.items():
        if meta.level != "error":
            continue
        checked += 1
        assert meta.meaning in out, f"{code.value} meaning missing"
        assert meta.rationale in out, f"{code.value} rationale missing"
        assert meta.fix in out, f"{code.value} fix missing"
    # A registry with no error-level code would skip the loop and pass.
    assert checked, "expected at least one error-level diagnostic code"


def test_version_is_stamped_in_the_header():
    out = generate_agents_md(version="1.2.3")
    assert out.startswith("# Protean 1.2.3\n")


def test_deterministic_for_the_same_version():
    first = generate_agents_md(version="9.9.9")
    second = generate_agents_md(version="9.9.9")
    assert first == second
    # Two empty outputs would also be equal.
    assert "## Do not break these rules" in first
    assert first.count("- **Do not** ") == len(_error_codes())


def test_codes_render_in_sorted_order_whatever_the_registry_order(monkeypatch):
    reversed_registry = dict(reversed(list(REGISTRY.items())))
    monkeypatch.setattr(agents, "REGISTRY", reversed_registry)
    registry_order = [
        code.value for code, meta in reversed_registry.items() if meta.level == "error"
    ]
    assert registry_order != sorted(registry_order)

    out = generate_agents_md(version="9.9.9")

    assert _CODE_ANCHOR.findall(out) == sorted(registry_order)
