"""Conformance check for a field built with ``Custom``."""

from __future__ import annotations

import json
from typing import Any

from protean.core.aggregate import BaseAggregate
from protean.domain import Domain
from protean.exceptions import ValidationError
from protean.fields.resolved import ResolvedField
from protean.fields.spec import _UNSET, FieldSpec
from protean.utils.reflection import fields


def run_custom_field_conformance(
    field: Any,
    *,
    valid_input: Any,
    expected: Any,
    invalid_input: Any,
) -> None:
    """Assert that a ``Custom`` field honours the custom-field contract.

    The harness declares a throwaway aggregate that carries the field. It then
    asserts each part of the contract:

    - Each validation stage. A missing value resolves to the default, or to
      ``None``. The cast parses a raw value into the type and rejects one it
      cannot parse.
    - The ``ResolvedField`` reflection that an adapter reads: ``required`` and a
      JSON-serializable ``as_dict``.
    - A serialize, persist, reload and event-replay round trip.

    The harness builds its own in-memory domain, so a third party needs nothing
    from Protean's own test tree to run it. It mirrors the adapter conformance
    harness in ``protean.integrations.pytest.adapter_conformance``.

    Args:
        field: A field built with ``Custom(...)``. A type checker sees
            ``Custom(Color)`` as ``Color``. At runtime the field is a declaration
            object. The hint is therefore ``Any``. The function checks the type
            of the real object at runtime.
        valid_input: A raw value the field should parse.
        expected: The value ``valid_input`` should parse to. The check compares
            with ``==``, so the custom type needs a meaningful ``__eq__``.
        invalid_input: A raw value the field should reject.

    Raises:
        AssertionError: The field breaks the custom-field contract.
    """
    if not isinstance(field, FieldSpec):
        raise TypeError(
            "run_custom_field_conformance expects a field built by Custom(); "
            f"got {type(field).__name__}"
        )
    # Every built-in factory returns a FieldSpec too, so the isinstance check
    # alone would let a String() through and report it as custom-field
    # conformance. Only Custom() stamps field_kind="custom".
    if field.field_kind != "custom":
        raise TypeError(
            "run_custom_field_conformance expects a field built by Custom(); "
            f"got a field of kind {field.field_kind!r}"
        )

    domain = Domain(name="CustomFieldConformance")
    domain.config["event_processing"] = "sync"

    # Besides the generated id, the aggregate carries only the field under test.
    # The assignment style lets ``resolve_fieldspecs`` collect the field.
    subject = type(
        "CustomFieldConformanceSubject",
        (BaseAggregate,),
        {"sample": field},
    )
    domain._register_framework_element(subject, fact_events=True)
    domain.init(traverse=False)

    with domain.domain_context():
        _assert_cast(subject, valid_input, expected)
        _assert_rejects_invalid(subject, invalid_input)
        _assert_empty_handling(subject, field)
        resolved = _assert_reflection(subject, field, expected)
        _assert_round_trip(domain, subject, valid_input, expected, resolved)


def _assert_cast(subject: Any, valid_input: Any, expected: Any) -> None:
    instance = subject(sample=valid_input)
    assert instance.sample == expected, (
        f"casting {valid_input!r} produced {instance.sample!r}, expected {expected!r}"
    )


def _assert_rejects_invalid(subject: Any, invalid_input: Any) -> None:
    try:
        subject(sample=invalid_input)
    except ValidationError:
        return
    raise AssertionError(
        f"{invalid_input!r} was accepted; the cast did not reject an invalid value"
    )


def _assert_empty_handling(subject: Any, field: FieldSpec) -> None:
    """Assert that an empty value short-circuits before the cast.

    A required field rejects a missing value with a ``ValidationError``. An
    optional field left unset takes its declared default. With no default, it
    takes ``None``. In both cases the field never calls the parser on a missing
    value.
    """
    if field.required:
        try:
            subject()
        except ValidationError:
            return
        raise AssertionError(
            "a required Custom field accepted a missing value; it must reject it"
        )

    instance = subject()

    if field.default is not _UNSET:
        # A missing value resolves to the declared default. It may be an
        # instance of the custom type, a raw value, or a callable producing
        # either. Pydantic does not run the parser over it.
        if callable(field.default):
            # Pydantic has already called the factory once, for ``instance``. The
            # check would wrongly fail a stateful or non-deterministic factory if
            # it called the factory again for an expected value. Such a field
            # still conforms. The check confirms that the field is wired to the
            # declared factory and leaves the value it produced alone.
            wired = subject.model_fields["sample"].default_factory
            assert wired is field.default, (
                f"an optional Custom field with a callable default should be "
                f"wired to that callable as its default factory; got {wired!r}"
            )
            return
        assert instance.sample == field.default, (
            f"an optional Custom field left unset should fall back to its "
            f"default {field.default!r}, got {instance.sample!r}"
        )
        return

    assert instance.sample is None, (
        f"an optional Custom field left unset should be None, got {instance.sample!r}"
    )


def _assert_reflection(subject: Any, field: FieldSpec, expected: Any) -> ResolvedField:
    resolved = fields(subject)["sample"]
    assert isinstance(resolved, ResolvedField), (
        f"expected a ResolvedField for the custom field, got {type(resolved).__name__}"
    )
    assert resolved.required == field.required, (
        f"ResolvedField.required is {resolved.required}, "
        f"but the field was declared required={field.required}"
    )
    _assert_json_encodable(
        resolved.as_dict(expected),
        f"as_dict({expected!r})",
    )
    return resolved


def _assert_json_encodable(serialized: Any, what: str) -> None:
    """Assert that the stored form of a custom value survives JSON encoding.

    Persistence and event payloads are JSON-encoded, so a value that ``as_dict``
    leaves unserialized breaks the round trip. ``json.dumps`` reports that as a
    ``TypeError``, or a ``ValueError`` for a cycle. The harness reports a contract
    violation as an ``AssertionError``. The function raises one and names the
    rule the value broke.
    """
    try:
        json.dumps(serialized)
    except (TypeError, ValueError) as exc:
        raise AssertionError(
            f"{what} returned {serialized!r}, which is not JSON-encodable "
            f"({exc}); as_dict must return a plain value, so implement to_dict() "
            f"on the custom type to return one"
        ) from exc


def _assert_round_trip(
    domain: Domain,
    subject: Any,
    valid_input: Any,
    expected: Any,
    resolved: ResolvedField,
) -> None:
    """Assert that a value survives a save, a reload and a replay of its fact event."""
    instance = subject(sample=valid_input)
    repository = domain.repository_for(subject)
    repository.add(instance)

    reloaded = repository.get(instance.id)
    assert reloaded.sample == expected, (
        f"reloaded value {reloaded.sample!r} does not equal the original {expected!r}"
    )
    # The reloaded value serializes the same way, so a second save would match.
    _assert_json_encodable(
        resolved.as_dict(reloaded.sample),
        "as_dict of the reloaded value",
    )

    store = domain.event_store
    fact_stream = f"{subject.meta_.stream_category}-fact-{instance.id}"
    messages = list(store.read_all(fact_stream))
    assert len(messages) > 0, (
        "expected a fact event on persistence but the stream was empty"
    )
    replayed: Any = messages[-1].to_domain_object()
    assert replayed.sample == expected, (
        f"value replayed from the fact event {replayed.sample!r} does not equal "
        f"the original {expected!r}"
    )
