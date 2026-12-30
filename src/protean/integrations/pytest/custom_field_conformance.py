"""Conformance check for a field that declares a converter and a serializer."""

from __future__ import annotations

from typing import Any

from protean.core.aggregate import BaseAggregate
from protean.domain import Domain
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields.resolved import ResolvedField
from protean.fields.spec import _FieldDeclaration
from protean.utils.reflection import fields


def run_custom_field_conformance(
    annotation: Any,
    field: Any,
    *,
    valid_input: Any,
    expected: Any,
    invalid_input: Any,
) -> None:
    """Assert that a field with a converter honours the custom-field contract.

    The harness declares ``sample: annotation = field`` on a throwaway aggregate,
    in its own in-memory domain. It then asserts each part of the contract:

    - The converter parses ``valid_input`` into ``expected`` and rejects
      ``invalid_input``.
    - A required field rejects a missing value. Any other field left unset takes
      its default.
    - The value equals ``expected`` after a save and a reload, and after a replay
      of the aggregate's fact event.

    Args:
        annotation: The field's annotation, such as ``Color``, ``Color | None`` or
            a shared field type.
        field: The ``field(...)`` call. Pass ``field()`` for a shared field type
            that sets the converter and the serializer.
        valid_input: A raw value the field should parse.
        expected: The value ``valid_input`` should parse to. The check compares
            with ``==``, so the custom type needs a meaningful ``__eq__``.
        invalid_input: A raw value the field should reject.

    Raises:
        AssertionError: The field breaks the custom-field contract.
        TypeError: ``field`` was not built by ``field()``, or the field has no
            converter and serializer.
        IncorrectUsageError: Protean refuses the declaration, such as a custom
            class with no converter.
    """
    if not isinstance(field, _FieldDeclaration):
        raise TypeError(
            "run_custom_field_conformance expects a second argument built by "
            f"field(); got {type(field).__name__}"
        )

    domain = Domain(name="CustomFieldConformance")
    domain.config["event_processing"] = "sync"

    # Besides the generated id, the aggregate carries only the field under test.
    subject = type(
        "CustomFieldConformanceSubject",
        (BaseAggregate,),
        {
            "__annotations__": {"sample": annotation},
            "__module__": __name__,
            "sample": field,
        },
    )
    domain._register_framework_element(subject, fact_events=True)
    domain.init(traverse=False)

    resolved = fields(subject)["sample"]
    if not isinstance(resolved, ResolvedField) or not resolved.has_converter:
        raise TypeError(
            "run_custom_field_conformance expects a field that sets converter "
            f"and serializer; a field annotated {annotation!r} sets neither"
        )

    with domain.domain_context():
        try:
            _assert_cast(subject, valid_input, expected)
            _assert_refused(
                subject,
                {"sample": invalid_input},
                f"{invalid_input!r} was accepted; the cast did not reject an "
                "invalid value",
            )
            _assert_empty_handling(subject, resolved)
            _assert_round_trip(domain, subject, valid_input, expected)
        except IncorrectUsageError as exc:
            # The class is built, so the only cause left is a serializer whose
            # output does not fit its return annotation.
            raise AssertionError(str(exc)) from exc


def _assert_cast(subject: Any, valid_input: Any, expected: Any) -> None:
    try:
        instance = subject(sample=valid_input)
    except ValidationError as exc:
        raise AssertionError(
            f"the field rejected the valid value {valid_input!r}: {exc}"
        ) from exc
    assert instance.sample == expected, (
        f"casting {valid_input!r} produced {instance.sample!r}, expected {expected!r}"
    )


def _assert_refused(subject: Any, values: dict[str, Any], message: str) -> None:
    try:
        subject(**values)
    except ValidationError:
        return
    raise AssertionError(message)


def _assert_empty_handling(subject: Any, resolved: ResolvedField) -> None:
    """Assert that a required field rejects a missing value, and any other takes its default."""
    if resolved.required:
        _assert_refused(
            subject, {}, "a required field accepted a missing value; it must reject it"
        )
        return

    try:
        instance = subject()
    except ValidationError as exc:
        raise AssertionError(f"the field rejected its own default: {exc}") from exc

    if subject.model_fields["sample"].default_factory is not None:
        # Pydantic has already called the factory for ``instance``. A second call
        # can return another value, so the check reads the value the field holds.
        assert instance.sample == resolved._converted(instance.sample), (
            f"a field left unset should hold the converted value of its "
            f"default_factory, got {instance.sample!r}"
        )
        return

    default = resolved._converted(resolved.default)
    assert instance.sample == default, (
        f"a field left unset should fall back to its default {default!r}, "
        f"got {instance.sample!r}"
    )


def _assert_round_trip(
    domain: Domain, subject: Any, valid_input: Any, expected: Any
) -> None:
    """Assert that a value survives a save, a reload and a replay of its fact event."""
    instance = subject(sample=valid_input)
    repository = domain.repository_for(subject)
    try:
        # A save builds the fact event, which converts the serialized value.
        repository.add(instance)
        reloaded = repository.get(instance.id)
    except ValidationError as exc:
        raise AssertionError(
            f"the round trip failed, because the field rejected the serializer's "
            f"output: {exc}"
        ) from exc
    assert reloaded.sample == expected, (
        f"the round trip through a save and a reload changed the value: got "
        f"{reloaded.sample!r}, expected {expected!r}"
    )

    fact_stream = f"{subject.meta_.stream_category}-fact-{instance.id}"
    messages = list(domain.event_store.read_all(fact_stream))
    assert len(messages) > 0, (
        "expected a fact event on persistence but the stream was empty"
    )
    replayed: Any = messages[-1].to_domain_object()
    assert replayed.sample == expected, (
        f"the round trip through the fact event changed the value: got "
        f"{replayed.sample!r}, expected {expected!r}"
    )
