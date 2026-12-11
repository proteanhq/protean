import pytest


@pytest.fixture(scope="module", autouse=True)
def _release_mypy_build():
    """Drop the last in-process mypy build after each module's tests.

    ``mypy.api.run`` keeps the modules of its last build in the global
    ``mypy.modules_state.modules_state``. That build holds over a million
    objects. The rest of the session never uses them, but every later garbage
    collection walks them.
    """
    yield

    try:
        from mypy.modules_state import modules_state
    except ImportError:
        return
    modules_state.modules = {}
    modules_state.node_fixer = None
