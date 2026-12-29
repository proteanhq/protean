from uuid import uuid4

import pytest

from protean import Aggregate, Command, Event
from protean.fields import auto, field

# Protean builds message metadata and records events with module-level helpers of
# these names. A subclass method with the same name never runs in their place.
_SHADOWED = (
    "_next_event_identity",
    "_recorded_event_headers",
    "_run_event_enrichers",
    "_parent_command_lineage",
    "_command_headers",
    "_enriched_domain_fields",
    "_parent_event_lineage",
    "_event_headers",
    "_raised_domain_fields",
    "_resolve_message_lineage",
    "_assemble_message_metadata",
)


def _raising(name):
    def method(self, *args, **kwargs):
        raise AssertionError(f"{name} on the subclass was called")

    return method


def _shadowing(base, name, declarations, **options):
    """Return a class that declares each ``name: (annotation, default)`` pair."""
    namespace = {name: _raising(name) for name in _SHADOWED}
    namespace["__annotations__"] = {
        field_name: annotation for field_name, (annotation, _) in declarations.items()
    }
    namespace.update(
        {field_name: default for field_name, (_, default) in declarations.items()}
    )
    namespace["__module__"] = __name__
    return type(name, (base,), namespace, **options)


Account = _shadowing(
    Aggregate,
    "Account",
    {"id": (str, auto(identifier=True)), "name": (str | None, None)},
)
Open = _shadowing(
    Command,
    "Open",
    {"account_id": (str, field(identifier=True, max_length=255))},
    part_of=Account,
)
Opened = _shadowing(
    Event,
    "Opened",
    {"account_id": (str, field(identifier=True, max_length=255))},
    part_of=Account,
)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Account)
    test_domain.register(Open)
    test_domain.register(Opened)
    test_domain.init(traverse=False)


def test_shadowing_methods_exist_on_the_subclasses():
    for cls in (Account, Open, Opened):
        for name in _SHADOWED:
            assert name in vars(cls)


def test_command_metadata_ignores_shadowing_methods():
    command = Open(account_id=str(uuid4()))

    assert command._metadata.headers.type == Open.__type__
    assert command._metadata.headers.time is not None
    assert command._metadata.domain.kind == "COMMAND"


def test_raise_ignores_shadowing_methods():
    account = Account(name="Primary")
    account_id = account.id

    account.raise_(Opened(account_id=account_id))

    assert len(account._events) == 1
    event = account._events[0]
    assert event._metadata.headers.type == Opened.__type__
    assert event._metadata.headers.id == f"test::account-{account_id}-0.1"
    assert event._metadata.domain.stream_category == "test::account"
