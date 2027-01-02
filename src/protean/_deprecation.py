"""Deprecation warning classes, and the helpers and registry that Protean code uses.

The module is internal. The warning class names stay stable, so a warning
filter in application code can name them.
"""

import functools
import sys
import types
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from typing import ParamSpec, TypeVar

_P = ParamSpec("_P")
_R = TypeVar("_R")


class ProteanDeprecationWarning(DeprecationWarning):
    """Base class for every deprecation warning Protean emits.

    Each removal version has its own subclass. A project can turn the warnings
    of one version into errors with the pytest ``filterwarnings`` entry
    ``error::protean._deprecation.RemovedInProtean020Warning``. Python's ``-W``
    flag cannot select such a class. It resolves the category before
    ``protean`` is importable.
    """


class RemovedInProtean017Warning(ProteanDeprecationWarning):
    """Marks API scheduled for removal in v0.17.0."""


class RemovedInProtean019Warning(ProteanDeprecationWarning):
    """Marks API scheduled for removal in v0.19.0."""


class RemovedInProtean020Warning(ProteanDeprecationWarning):
    """Marks API scheduled for removal in v0.20.0."""


class RemovedInProtean021Warning(ProteanDeprecationWarning):
    """Marks API scheduled for removal in v0.21.0."""


class RemovedInProtean10Warning(ProteanDeprecationWarning):
    """Marks API deprecated during the 0.x series and removed at v1.0.0."""


# Each removal version needs its own subclass in this map, so a warning filter
# can target the warnings of one version.
_REMOVAL_WARNINGS: dict[str, type[ProteanDeprecationWarning]] = {
    "0.17.0": RemovedInProtean017Warning,
    "0.19.0": RemovedInProtean019Warning,
    "0.20.0": RemovedInProtean020Warning,
    "0.21.0": RemovedInProtean021Warning,
    "1.0.0": RemovedInProtean10Warning,
}


def _warning_for_removal(removal: str) -> type[ProteanDeprecationWarning]:
    try:
        return _REMOVAL_WARNINGS[removal]
    except KeyError:
        known = ", ".join(sorted(_REMOVAL_WARNINGS))
        raise ValueError(
            f"No Protean deprecation warning class for removal version "
            f"{removal!r}. Use a canonical X.Y.Z version (known: {known}) or add "
            f"a RemovedInProteanXXWarning subclass in protean/_deprecation.py."
        ) from None


def warn_deprecated(
    subject: str,
    *,
    removal: str | None = None,
    alternative: str | None = None,
    stacklevel: int = 2,
) -> None:
    """Emit a Protean deprecation warning with the standard message.

    Args:
        subject: What is deprecated, as it reads at the start of a sentence,
            such as ``"--debug"`` or ``"old_helper()"``.
        removal: The ``X.Y.Z`` version that removes the API. ``None`` means
            no removal is scheduled. A version with its own warning class
            selects that class. ``None`` or an unknown version selects
            :class:`ProteanDeprecationWarning`, and the call does not raise.
            The message ends with "Will be removed in v<removal>." whenever
            ``removal`` is given, known or not.
        alternative: A full sentence that tells the caller what to use
            instead, such as ``"Use --log-level DEBUG instead."``.
        stacklevel: The frame the warning points at, counted from the caller
            of this function as in ``warnings.warn``. The default ``2`` points
            at the caller of the deprecated function when a decorator wrapper
            or a shared helper makes the call. Pass ``1`` from the body of the
            deprecated code.
    """
    parts = [f"{subject} is deprecated."]
    if alternative:
        parts.append(alternative)
    if removal:
        parts.append(f"Will be removed in v{removal}.")

    # The base class covers an unknown version, so a warning never raises inside
    # the deprecated code path. ``@deprecated`` checks the version at import.
    category: type[ProteanDeprecationWarning] = (
        _REMOVAL_WARNINGS.get(removal, ProteanDeprecationWarning)
        if removal
        else ProteanDeprecationWarning
    )
    warnings.warn(
        " ".join(parts),
        category,
        # Adding this function's own frame makes ``stacklevel`` count as it does
        # in ``warnings.warn``.
        stacklevel=stacklevel + 1,
    )


def _is_protean_module(name: object) -> bool:
    return name == "protean" or (isinstance(name, str) and name.startswith("protean."))


def external_stacklevel() -> int:
    """Return a ``stacklevel`` that points at the first frame outside Protean.

    The count starts at the caller of this function. :func:`warn_deprecated`
    and :func:`warn_from_registry` count ``stacklevel`` the same way. Either of
    them takes the result as it is. A frame is Protean code when its module is
    ``protean`` or a module under ``protean.``. A user package such as
    ``protean_app`` is user code.
    When every frame is Protean code, the result points past the top of the
    stack and ``warnings.warn`` attributes the warning to ``sys``.
    """
    # A fixed ``stacklevel`` fails here because entry points reach the warn
    # site through different numbers of framework frames. A class statement with
    # ``domain=`` and a ``domain.register(Cls)`` call differ in that number.
    frame: types.FrameType | None = sys._getframe(1)
    stacklevel = 1
    while frame is not None and _is_protean_module(frame.f_globals.get("__name__")):
        frame = frame.f_back
        stacklevel += 1
    return stacklevel


def deprecated(
    *,
    removal: str,
    alternative: str | None = None,
    subject: str | None = None,
) -> Callable[[Callable[_P, _R]], Callable[_P, _R]]:
    """Return a decorator that warns on every call and then calls the function.

    Args:
        removal: The ``X.Y.Z`` version that removes the function.
        alternative: A full sentence that tells the caller what to use
            instead.
        subject: The name the warning gives the deprecated API. Defaults to
            ``"<function name>()"``. Pass the qualified name for a method. The
            caller then sees which class the method belongs to.

    Raises:
        ValueError: At decoration time, when ``removal`` has no warning class.

    Example::

        @deprecated(removal="0.19.0", alternative="Use new_helper() instead.")
        def old_helper(value): ...
    """
    # The lookup raises at import for an unknown version, before any call.
    _warning_for_removal(removal)

    def decorator(func: Callable[_P, _R]) -> Callable[_P, _R]:
        @functools.wraps(func)
        def wrapper(*args: _P.args, **kwargs: _P.kwargs) -> _R:
            warn_deprecated(
                subject or f"{func.__name__}()",
                removal=removal,
                alternative=alternative,
            )
            return func(*args, **kwargs)

        return wrapper

    return decorator


_MINOR_RELEASES_BEFORE_REMOVAL = 2


def _major_minor(version: str) -> tuple[int, int]:
    major, minor, *_ = version.split(".")
    return int(major), int(minor)


def _check_removal_floor(slug: str, since: str, removal: str) -> None:
    """Raise ``ValueError`` when ``removal`` comes too soon after ``since``.

    A deprecated name warns in at least two minor releases before the one that
    removes it. A removal in a later major version always passes.
    """
    since_major, since_minor = _major_minor(since)
    earliest = (since_major, since_minor + _MINOR_RELEASES_BEFORE_REMOVAL)
    if _major_minor(removal) < earliest:
        raise ValueError(
            f"Deprecation {slug!r} is removed in {removal}, less than "
            f"{_MINOR_RELEASES_BEFORE_REMOVAL} minor releases after {since}. "
            f"The earliest removal version is {earliest[0]}.{earliest[1]}.0."
        )


@dataclass(frozen=True)
class Deprecation:
    """One active deprecation, and whether ``protean check`` can detect its use.

    ``detection`` takes one of two values:

    - ``"check"``: a ``protean check`` rule detects the use on a built domain.
      ``check_code`` is the diagnostic code the rule emits.
      ``detection_hint`` is a token in the diagnostic's message, such as the
      deprecated name, and it tells apart entries that share a code.
      ``reason`` stays unset. ``protean check`` holds no such rule, so the
      coverage audit test fails for a ``"check"`` entry until a rule and a
      test that proves it fires are added.
    - ``"runtime"``: the use has no static site, so only the per-version
      ``DeprecationWarning`` detects it. ``reason`` records why ``protean
      check`` cannot see it. ``check_code`` and ``detection_hint`` stay unset.

    Raises:
        ValueError: When ``removal`` has no warning class, ``removal`` is
            less than two minor releases after ``since``, ``detection`` has
            another value, or the fields do not match the ``detection`` value.
    """

    slug: str
    name: str
    since: str
    removal: str
    detection: str
    alternative: str | None = None
    detection_hint: str | None = None
    check_code: str | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        # A typo in the removal version raises at import, as in ``@deprecated``.
        _warning_for_removal(self.removal)
        _check_removal_floor(self.slug, self.since, self.removal)
        if self.detection not in ("check", "runtime"):
            raise ValueError(
                f"Deprecation {self.slug!r} has detection={self.detection!r}; "
                f"expected 'check' or 'runtime'."
            )
        if self.detection == "check":
            if not self.detection_hint:
                raise ValueError(
                    f"Deprecation {self.slug!r} is detection='check' but has no "
                    f"detection_hint (the token that proves its rule fired)."
                )
            if not self.check_code:
                raise ValueError(
                    f"Deprecation {self.slug!r} is detection='check' but has no "
                    f"check_code (the diagnostic code its rule emits)."
                )
            if self.reason:
                raise ValueError(
                    f"Deprecation {self.slug!r} is detection='check' but also "
                    f"carries a runtime `reason`; a check entry is proven by its "
                    f"rule, not a reason."
                )
        else:
            if not self.reason:
                raise ValueError(
                    f"Deprecation {self.slug!r} is detection='runtime' but records "
                    f"no reason for why `protean check` cannot see it statically."
                )
            if self.detection_hint or self.check_code:
                raise ValueError(
                    f"Deprecation {self.slug!r} is detection='runtime' but carries "
                    f"a static detection_hint/check_code; a runtime entry has no "
                    f"firing check rule."
                )


# Every framework deprecation has an entry in this table.
# :func:`warn_from_registry` and :func:`deprecated_from_registry` read the
# removal version and the alternative from the entry. A framework warning
# therefore cannot exist without an entry.
# ``tests/ir/test_deprecation_coverage_audit.py`` fails when a module calls
# ``warn_deprecated`` or ``@deprecated`` directly. The one exception is an event
# the user declares deprecated. Its removal version comes from the event's meta.
# The same audit test fails when an entry uses ``"check"`` detection, because
# ``protean check`` holds no rule for one. :class:`Deprecation` raises
# ``ValueError`` when a ``"runtime"`` entry records no reason.
DEPRECATIONS: dict[str, Deprecation] = {
    entry.slug: entry
    for entry in (
        Deprecation(
            slug="dao_update",
            name="`DAO.update()`",
            since="0.18.0",
            removal="0.20.0",
            detection="runtime",
            alternative=(
                "Load the aggregate, invoke a behaviour method that applies the "
                "change, and persist it with `repository.add()` instead."
            ),
            reason=(
                "An imperative method call has no static declaration site for a "
                "rule to read off a built domain; the per-call "
                "RemovedInProtean020Warning is the only detector."
            ),
        ),
        Deprecation(
            slug="queryset_update",
            name="`QuerySet.update()`",
            since="0.18.0",
            removal="0.20.0",
            detection="runtime",
            alternative=(
                "Load the matched aggregates, invoke a behaviour method on each, "
                "and persist each one with `repository.add()` instead."
            ),
            reason=(
                "An imperative method call has no static declaration site for a "
                "rule to read off a built domain; the per-call "
                "RemovedInProtean020Warning is the only detector."
            ),
        ),
        Deprecation(
            slug="supervisor_debug",
            name="`debug=` argument on `Supervisor`",
            since="0.18.0",
            removal="0.20.0",
            detection="runtime",
            alternative='Pass `log_level="DEBUG"` instead.',
            reason=(
                "A constructor argument passed at runtime has no static "
                "declaration site for a rule to read off a built domain; the "
                "per-call RemovedInProtean020Warning is the only detector."
            ),
        ),
        Deprecation(
            slug="reloader_debug",
            name="`debug=` argument on `Reloader`",
            since="0.18.0",
            removal="0.20.0",
            detection="runtime",
            alternative='Pass `log_level="DEBUG"` instead.',
            reason=(
                "A constructor argument passed at runtime has no static "
                "declaration site for a rule to read off a built domain; the "
                "per-call RemovedInProtean020Warning is the only detector."
            ),
        ),
        Deprecation(
            slug="pm_sequential_by_non_boolean",
            name="non-boolean `sequential_by` on a process manager",
            since="0.18.0",
            removal="0.20.0",
            detection="runtime",
            alternative=(
                "Set `sequential_by=True`. A process manager partitions each "
                "handled event's category by the field its `correlate` maps "
                "(ADR-0028)."
            ),
            reason=(
                "`domain.init()` stores the value back as a boolean, so a built "
                "domain no longer carries it for a rule to read; the "
                "RemovedInProtean020Warning at init is the only detector."
            ),
        ),
        Deprecation(
            slug="adapter_conformance_plugin",
            name="`protean.integrations.pytest.adapter_conformance` plugin",
            since="0.19.0",
            removal="0.21.0",
            detection="runtime",
            alternative=(
                "Run `protean test test-adapter --provider <name>` from a source "
                "checkout instead."
            ),
            reason=(
                "A pytest plugin loaded by name has no declaration site on a "
                "built domain for a rule to read; the RemovedInProtean021Warning "
                "raised on import is the only detector."
            ),
        ),
        Deprecation(
            slug="get_generic_test_dir",
            name="`protean.testing.get_generic_test_dir()`",
            since="0.19.0",
            removal="0.21.0",
            detection="runtime",
            alternative=(
                "Run `protean test test-adapter --provider <name>` from a source "
                "checkout instead."
            ),
            reason=(
                "An imperative function call has no static declaration site for "
                "a rule to read off a built domain; the per-call "
                "RemovedInProtean021Warning is the only detector."
            ),
        ),
        Deprecation(
            slug="test_adapter_marker_capabilities",
            name="The pytest marker names of `protean test test-adapter --capabilities`",
            since="0.19.0",
            removal="0.21.0",
            detection="runtime",
            alternative=(
                "Pass a `DatabaseCapabilities` flag, such as `CRUD` or "
                "`TRANSACTIONS`, or a named set such as `BASIC_STORAGE`, instead."
            ),
            reason=(
                "A command-line value has no static declaration site for a rule "
                "to read off a built domain; the per-call "
                "RemovedInProtean021Warning is the only detector."
            ),
        ),
        Deprecation(
            slug="test_adapter_test_dir",
            name="`protean test test-adapter --test-dir`",
            since="0.19.0",
            removal="0.21.0",
            detection="runtime",
            alternative=(
                "Omit it: the command runs each port's conformance suite from "
                "one fixed folder in the Protean repository."
            ),
            reason=(
                "A command-line option has no static declaration site for a rule "
                "to read off a built domain; the per-call "
                "RemovedInProtean021Warning is the only detector."
            ),
        ),
        Deprecation(
            slug="generate_proto_schemas",
            name="`protean.ir.generators.protobuf.generate_proto_schemas()`",
            since="0.19.0",
            removal="0.21.0",
            detection="runtime",
            alternative='Call `write_schemas(..., fmt="protobuf")` instead.',
            reason=(
                "An imperative function call has no static declaration site for "
                "a rule to read off a built domain; the per-call "
                "RemovedInProtean021Warning is the only detector."
            ),
        ),
        Deprecation(
            slug="generate_proto_schema_standalone",
            name=(
                "`protean.ir.generators.protobuf.generate_proto_schema()` "
                "called without `import_path`"
            ),
            since="0.19.0",
            removal="0.21.0",
            detection="runtime",
            alternative='Call `write_schemas(..., fmt="protobuf")` instead.',
            reason=(
                "An imperative function call has no static declaration site for "
                "a rule to read off a built domain; the per-call "
                "RemovedInProtean021Warning is the only detector."
            ),
        ),
        Deprecation(
            slug="min_versions_before_removal",
            name=(
                "`[compatibility.deprecation] min_versions_before_removal` in "
                "`.protean/config.toml`"
            ),
            since="0.19.0",
            removal="0.21.0",
            detection="runtime",
            alternative=(
                "The key has no effect. Remove it from the file. The `removal` "
                "version declared on an element or field states when its removal "
                "is due."
            ),
            reason=(
                "The key is in a settings file that a built domain does not "
                "hold; the RemovedInProtean021Warning raised when the file is "
                "loaded is the only detector."
            ),
        ),
        Deprecation(
            slug="pydantic_validators_and_config",
            name=(
                "Pydantic `@field_validator`, `@validator` and `model_config` "
                "overrides on a domain class"
            ),
            since="0.19.0",
            removal="0.21.0",
            detection="runtime",
            alternative=(
                "Check one value with `field(validators=[...])`. State a rule "
                "across fields as an `@invariant` on an aggregate, an entity or "
                "a value object. Normalize a value in a factory method."
            ),
            reason=(
                "`protean check` holds no rule for Pydantic validators or "
                "settings; the RemovedInProtean021Warning raised when the class "
                "is created is the only detector."
            ),
        ),
        Deprecation(
            slug="enable_outbox_setting",
            name="`enable_outbox` in the domain configuration",
            since="0.19.0",
            removal="0.21.0",
            detection="runtime",
            alternative="Set `[outbox] enabled = true` instead.",
            reason=(
                "`protean check` holds no rule for a configuration value; the "
                "RemovedInProtean021Warning at `domain.init()` is the only "
                "detector."
            ),
        ),
        Deprecation(
            slug="stream_default_turns_on_outbox",
            name=(
                "Turning on the outbox through "
                '`server.default_subscription_type = "stream"`'
            ),
            since="0.19.0",
            removal="0.21.0",
            detection="runtime",
            alternative=(
                "Keep the subscription type, and set `[outbox] enabled = true`."
            ),
            reason=(
                "`protean check` holds no rule for a configuration value; the "
                "RemovedInProtean021Warning at `domain.init()` is the only "
                "detector."
            ),
        ),
    )
}


def warn_from_registry(slug: str, subject: str, *, stacklevel: int = 2) -> None:
    """Emit the warning for the registered deprecation ``slug``.

    The removal version and the alternative come from ``DEPRECATIONS[slug]``.
    A slug with no entry raises ``KeyError``. The caller passes
    ``subject``, because a call site can build it at run time.
    ``stacklevel`` counts from the caller of this function, as in
    :func:`warn_deprecated`.
    """
    entry = DEPRECATIONS[slug]
    warn_deprecated(
        subject,
        removal=entry.removal,
        alternative=entry.alternative,
        stacklevel=stacklevel + 1,
    )


def deprecated_from_registry(
    slug: str,
) -> Callable[[Callable[_P, _R]], Callable[_P, _R]]:
    """Return :func:`deprecated` set up from the registered deprecation ``slug``.

    The removal version, the alternative and the subject come from
    ``DEPRECATIONS[slug]``. A slug with no entry raises ``KeyError`` at import.
    """
    entry = DEPRECATIONS[slug]
    return deprecated(
        removal=entry.removal,
        alternative=entry.alternative,
        # The entry's name matches the docs and says more than the function name.
        subject=entry.name.replace("`", ""),
    )
