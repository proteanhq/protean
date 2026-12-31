"""The ``protean`` module exports a base class for every element kind."""

import importlib

import pytest

import protean
from protean.core.projector import on as projector_on
from protean.exceptions import NotSupportedError

MODULES = {
    "Aggregate": "aggregate",
    "ApplicationService": "application_service",
    "Command": "command",
    "CommandHandler": "command_handler",
    "DatabaseModel": "database_model",
    "DomainService": "domain_service",
    "Entity": "entity",
    "Event": "event",
    "EventHandler": "event_handler",
    "EventSourcedRepository": "event_sourced_repository",
    "ProcessManager": "process_manager",
    "Projection": "projection",
    "Projector": "projector",
    "Query": "query",
    "QueryHandler": "query_handler",
    "Repository": "repository",
    "Subscriber": "subscriber",
    "Upcaster": "upcaster",
    "ValueObject": "value_object",
}


@pytest.mark.parametrize("name", MODULES)
def test_protean_exports_the_element_base(name):
    module = importlib.import_module(f"protean.core.{MODULES[name]}")
    base = getattr(protean, name)

    assert name in protean.__all__
    assert base is getattr(module, name)
    assert (base.__module__, base.__qualname__) == (module.__name__, name)


@pytest.mark.parametrize("name", MODULES)
def test_the_name_with_the_base_prefix_is_gone(name):
    old_name = f"Base{name}"

    with pytest.raises(ImportError, match=old_name):
        exec(f"from protean.core.{MODULES[name]} import {old_name}", {})
    with pytest.raises(ImportError, match=old_name):
        exec(f"from protean import {old_name}", {})


@pytest.mark.parametrize("name", MODULES)
def test_an_element_base_cannot_be_instantiated(name):
    with pytest.raises(NotSupportedError) as exc:
        getattr(protean, name)()

    assert str(exc.value) == f"{name} cannot be instantiated"


def test_the_projector_on_decorator_is_exported():
    assert protean.on is projector_on
    assert "on" in protean.__all__
