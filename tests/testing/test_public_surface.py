import pytest


def _star_import():
    namespace: dict[str, object] = {}
    exec("from protean.testing import *", namespace)
    return {name for name in namespace if not name.startswith("__")}


EXPECTED = {
    "given",
    "EventLog",
    "AggregateResult",
    "ProcessResult",
    "drain",
    "process_and_wait",
    "EventSequence",
    "ProcessManagerResult",
    "ProjectionResult",
    "assert_chain",
    "assert_snapshot",
    "get_generic_test_dir",
}


def test_star_import_binds_exactly_the_public_dsl():
    # EXPECTED is a fixed set, so this test fails when a name leaves `__all__`.
    assert _star_import() == EXPECTED


def test_all_lists_the_public_dsl():
    from protean import testing

    assert set(testing.__all__) == EXPECTED


@pytest.mark.parametrize("name", ["assert_valid", "assert_invalid"])
def test_removed_invariant_helpers_are_not_importable(name):
    with pytest.raises(ImportError, match=name):
        exec(f"from protean.testing import {name}", {})


def test_incidental_imports_are_not_exported():
    # Without `__all__`, `import *` would import these module-level names. It never
    # imports a name that starts with an underscore, so the test leaves those out.
    exported = _star_import()
    assert "Message" not in exported
    assert "fqn" not in exported
    assert "warnings" not in exported
