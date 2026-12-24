"""Pytest plugin that records each test's lines and reads under the test's name.

`scripts/test_map.py` loads this plugin. A test's name covers its body, its
fixtures and the child processes it starts.
"""

from __future__ import annotations

import multiprocessing.context
from collections.abc import Generator
from typing import Any

import protean_map_recorder
import pytest
from coverage import Coverage

# The contexts being recorded, innermost last.
_stack: list[str] = [""]


def _switch() -> None:
    recorder = protean_map_recorder.current
    if recorder is not None:
        recorder.switch(_stack[-1])
    cov = Coverage.current()
    if cov is not None:
        cov.switch_context(_stack[-1])


def _enter(context: str) -> None:
    _stack.append(context)
    _switch()


def _leave() -> None:
    _stack.pop()
    _switch()


def _function_id(item: pytest.Item) -> str:
    """Return the node ID without its parametrize suffix."""
    return item.nodeid.partition("[")[0]


def _fixture_context(fixturedef: pytest.FixtureDef[Any]) -> str:
    return f"{protean_map_recorder.FIXTURE_PREFIX}{fixturedef.baseid}::{fixturedef.argname}"


def pytest_configure() -> None:
    # A fork server starts once and keeps the environment of the test that started
    # it, and its children save no coverage data. A spawned child gets the
    # environment of its own test and saves its data.
    contexts: dict[str, Any] = multiprocessing.context._concrete_contexts
    if "forkserver" in contexts:
        contexts["forkserver"] = contexts["spawn"]


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: pytest.Item) -> Generator[None, Any, Any]:
    _enter(_function_id(item))
    try:
        return (yield)
    finally:
        _leave()


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown(item: pytest.Item) -> None:
    """Link the test to the shared fixtures it used, cached ones included."""
    recorder = protean_map_recorder.current
    request = getattr(item, "_request", None)
    if recorder is None or not request:
        return
    test = _function_id(item)
    for fixturedef in request._fixture_defs.values():
        if fixturedef.scope != "function":
            recorder.uses(test, _fixture_context(fixturedef))


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_fixture_setup(
    fixturedef: pytest.FixtureDef[Any],
) -> Generator[None, Any, Any]:
    if fixturedef.scope == "function":
        return (yield)
    context = _fixture_context(fixturedef)
    recorder = protean_map_recorder.current
    if recorder is not None:
        recorder.uses(_stack[-1], context)
    _enter(context)
    try:
        return (yield)
    finally:
        _leave()
        # Finalizers run in reverse order, so this one runs before the fixture's
        # own teardown. `pytest_fixture_post_finalizer` runs after it.
        fixturedef.addfinalizer(lambda: _enter(context))


def pytest_fixture_post_finalizer(fixturedef: pytest.FixtureDef[Any]) -> None:
    if fixturedef.scope != "function" and _stack[-1] == _fixture_context(fixturedef):
        _leave()
