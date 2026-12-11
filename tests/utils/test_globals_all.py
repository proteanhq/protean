EXPECTED = {"current_domain", "current_uow", "g"}


def _star_import():
    namespace: dict[str, object] = {}
    exec("from protean.utils.globals import *", namespace)
    return {name for name in namespace if not name.startswith("__")}


def test_all_lists_only_the_public_proxies():
    from protean.utils import globals as globals_mod

    assert globals_mod.__all__ == ["current_domain", "current_uow", "g"]


def test_star_import_binds_exactly_the_public_proxies():
    # A comparison with `set(__all__)` would still pass after a proxy left
    # `__all__`.
    assert _star_import() == EXPECTED


def test_incidental_imports_are_not_exported():
    # Without an explicit `__all__`, `import *` would bind these module-level
    # imports and the module logger. `import *` skips underscore names such as
    # `_find_domain` even without `__all__`. An assertion on them would prove
    # nothing.
    exported = _star_import()
    assert "logging" not in exported
    assert "warnings" not in exported
    assert "partial" not in exported
    assert "LocalProxy" not in exported
    assert "LocalStack" not in exported
    assert "logger" not in exported
