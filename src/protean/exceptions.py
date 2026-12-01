"""Exceptions that Protean raises, and its deprecation warning category."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from typing_extensions import override

# Users filter on this stable public category to turn Protean deprecations into
# errors in CI (ADR-0004).
from protean._deprecation import ProteanDeprecationWarning

if TYPE_CHECKING:
    from collections.abc import Sequence

    from protean.ir.diagnostics import CodeMeta, DiagnosticCode

__all__ = [
    "CommandExpiredError",
    "ConfigurationError",
    "DatabaseError",
    "DeserializationError",
    "DuplicateCommandError",
    "ExpectedVersionError",
    "IncorrectUsageError",
    "InsufficientDataError",
    "InvalidDataError",
    "InvalidOperationError",
    "InvalidStateError",
    "NoDomainException",
    "NotSupportedError",
    "ObjectNotFoundError",
    "ProteanDeprecationWarning",
    "ProteanException",
    "ProteanExceptionWithMessage",
    "SendError",
    "TooManyObjectsError",
    "TransactionError",
    "ValidationError",
]

_SECURITY_DETAIL_MAX_LEN = 256


def _emit_security_event(event_type: str, args: tuple[Any, ...]) -> None:
    """Log *event_type* to the ``protean.security`` logger while a domain handler runs.

    Logs only when ``g.message_in_context`` is set, as for ``invariant_failed``.
    Protean then logs no exception that a test, a REPL or a recovering framework
    path builds.
    """
    # ``protean.domain.context`` imports ``protean.adapters``, which imports this
    # module. A module-level import here breaks package initialization.
    from protean.domain.context import has_domain_context  # noqa: PLC0415
    from protean.integrations.logging import log_security_event  # noqa: PLC0415
    from protean.utils.globals import g  # noqa: PLC0415

    if not has_domain_context() or g.get("message_in_context") is None:
        return

    detail = str(args[0])[:_SECURITY_DETAIL_MAX_LEN] if args else ""
    log_security_event(event_type, detail=detail)


def _normalize_codes(
    code: DiagnosticCode | str | None,
    codes: Sequence[DiagnosticCode | str] | None,
) -> list[str]:
    """Merge *code* and *codes* into code strings without duplicates, in order.

    *codes* wins when both are given. A single code or string passed as *codes*
    counts as one code. ``str()`` turns a ``DiagnosticCode`` into its plain value,
    so the list pickles without the enum and without importing ``protean.ir``.
    """
    if codes is not None:
        if isinstance(codes, str):
            return [str(codes)]
        return list(dict.fromkeys(str(c) for c in codes))
    if code is not None:
        return [str(code)]
    return []


class ProteanException(Exception):
    """Base class for every exception Protean raises.

    A raise site may attach a diagnostic code and location to the message.
    ``rationale`` and ``fix`` then come from the diagnostics registry, as for an IR
    build diagnostic. ``code`` holds the code when the raise carries exactly one,
    and ``None`` otherwise. ``codes`` holds every code once.

    Args:
        code: The diagnostic code for the failure.
        codes: Every diagnostic code of a raise that merges several failures.
            Invariants that fail together raise this way. It wins over *code*.
        location: Where in the domain the failure happened.
        **kwargs: ``extra_info`` is kept as an attribute. Other keys are ignored.
    """

    def __init__(
        self,
        *args: Any,
        code: DiagnosticCode | str | None = None,
        codes: Sequence[DiagnosticCode | str] | None = None,
        location: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args)

        self.extra_info = kwargs.get("extra_info")
        self.codes: list[str] = _normalize_codes(code, codes)
        self.code: str | None = self.codes[0] if len(self.codes) == 1 else None
        self.location: str | None = location

    @property
    def rationale(self) -> str | None:
        """The registry rationale for ``code``, or ``None``."""
        meta = self._resolved()
        return meta.rationale if meta is not None else None

    @property
    def fix(self) -> str | None:
        """The registry fix for ``code``, or ``None``."""
        meta = self._resolved()
        return meta.fix if meta is not None else None

    def _resolved(self) -> CodeMeta | None:
        # A code renamed or removed since the exception was pickled resolves to
        # ``None``. Reading a coded exception then never raises. The import waits
        # until a read, because ``protean.ir`` imports this module.
        if self.code is None:
            return None
        from protean.ir.diagnostics import (  # noqa: PLC0415
            DiagnosticCode,
            resolve,
        )

        try:
            return resolve(DiagnosticCode(self.code))
        except (ValueError, KeyError):
            return None

    @override
    def __reduce__(self) -> tuple[Any, tuple[Any, ...], dict[str, Any]]:
        # The state holds only the diagnostic attributes. A subclass attribute such
        # as ``DatabaseError.original_exception`` often holds a driver error that
        # cannot be pickled. The outbox and the broker pickle this exception.
        return (self.__class__, self.args[:1], self._diagnostic_state())

    def _diagnostic_state(self) -> dict[str, Any]:
        return {"code": self.code, "codes": self.codes, "location": self.location}


class ProteanExceptionWithMessage(ProteanException):
    """Base class for an exception that carries error messages, often keyed by field.

    Args:
        messages: A message, a list of messages, or a mapping from field name to
            its messages.
        traceback: The formatted traceback of the error that caused this one.
    """

    def __init__(
        self,
        messages: dict[str, list[str]] | list[str] | str,
        traceback: str | None = None,
        **kwargs: Any,
    ) -> None:
        self.messages = messages
        self.traceback = traceback

        super().__init__(**kwargs)

    @override
    def __str__(self) -> str:
        if isinstance(self.messages, dict):
            return f"{dict(self.messages)}"
        return f"{self.messages}"

    @override
    def __reduce__(self) -> tuple[Any, tuple[Any, ...], dict[str, Any]]:
        # Rebuilding with ``self.__class__`` keeps a ``ValidationError`` a
        # ``ValidationError`` after the broker, so ``except ValidationError`` still
        # catches it.
        return (self.__class__, (self.messages,), self._diagnostic_state())


class NoDomainException(ProteanException):
    """Raised when no domain can be found or loaded in a module."""


class ConfigurationError(ProteanException):
    """Raised when the domain configuration is invalid.

    Examples are a missing required setting, a database model registered twice, and
    an incorrect association.
    """


class ObjectNotFoundError(ProteanException):
    """Raised when the requested object does not exist.

    An API can map it to HTTP 404.
    """


class TooManyObjectsError(ProteanException):
    """Raised when a lookup that expects one object finds several."""


class InsufficientDataError(ProteanException):
    """Raised when an object receives too little data."""


class InvalidDataError(ProteanExceptionWithMessage):
    """Raised when data has an invalid type or value."""


class InvalidStateError(ProteanException):
    """Raised when the state of an object does not permit the operation.

    An API can map it to HTTP 409 (Conflict). Raised inside a domain handler, it
    logs an ``invalid_state`` event to the ``protean.security`` logger.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        _emit_security_event("invalid_state", args)


class InvalidOperationError(ProteanException):
    """Raised when the operation is not permitted.

    Raised inside a domain handler, it logs an ``invalid_operation`` event to the
    ``protean.security`` logger.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        _emit_security_event("invalid_operation", args)


class NotSupportedError(ProteanException):
    """Raised when an object does not support the operation."""


class IncorrectUsageError(ProteanException):
    """Raised when the use of a domain element violates Protean's principles."""


class ValidationError(ProteanExceptionWithMessage):
    """Raised when validation fails on a field. Validators and custom fields raise it.

    When an element's field validation fails, ``messages`` is a plain
    ``dict[str, list[str]]`` keyed by field name. When a field validator raises a
    dict, Protean joins each key to the field name with a dot, and nested keys the
    same way. For example, ``{"code": {"inner": ["m"]}}`` raised on field ``b``
    gives ``{"b.code.inner": ["m"]}``. ``codes`` holds the codes the validators
    raised, each once.
    """


class DatabaseError(ProteanException):
    """Raised when a database operation fails.

    Args:
        original_exception: The driver error that caused the failure.
    """

    def __init__(
        self,
        message: str,
        original_exception: BaseException | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(message, **kwargs)
        self.original_exception = original_exception


class SendError(ProteanException):
    """Raise from application code when a send to an external service fails.

    Protean does not raise it itself. The default transient-retry exception set
    includes it, so a handler that raises it is retried when transient retry is
    enabled.
    """


class ExpectedVersionError(ProteanException):
    """Raised when an event stream's version differs from the expected version."""


class TransactionError(ProteanException):
    """Raised when a transaction fails to commit or fails during processing."""


class DuplicateCommandError(ProteanException):
    """Raised for a duplicate idempotency key when ``raise_on_duplicate=True`` is set.

    Args:
        original_result: The result of the first successful processing.
    """

    def __init__(
        self, message: str, original_result: Any = None, **kwargs: Any
    ) -> None:
        super().__init__(message, **kwargs)
        self.original_result = original_result


class CommandExpiredError(ProteanException):
    """Raised when a command is processed after its deadline has passed.

    It stops a stale command from running after a long queue delay.
    """

    def __init__(
        self,
        message: str,
        command_type: str | None = None,
        deadline: datetime | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(message, **kwargs)
        self.command_type = command_type
        self.deadline = deadline


class DeserializationError(ProteanException):
    """Raised when a message cannot be deserialized.

    Args:
        message_id: The identifier of the message that failed.
        error: A description of the failure.
        context: Details about the message and the failure.
    """

    def __init__(
        self,
        message_id: str,
        error: str,
        context: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        self.message_id = message_id
        self.error = error
        self.context = context or {}
        super().__init__(
            f"Failed to deserialize message {message_id}: {error}", **kwargs
        )

    @override
    def __repr__(self) -> str:
        return f"DeserializationError(message_id='{self.message_id}', error='{self.error}', context={self.context})"
