"""Find each text identifier that needs a ``max_length``, and name the call that replaces it.

A database cannot index text with no length. A length is the author's choice, so the
command only reports these fields.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import override

from protean.upgrade_rewrite.annotation_shapes import names_text
from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import ClassRef, ProjectClasses, is_false
from protean.upgrade_rewrite.field_defaults import DefaultSorter
from protean.upgrade_rewrite.field_names import (
    IDENTITY_FIELDS,
    FieldCall,
    bound_arguments,
    declared_name,
    error_messages_text,
    resolve_new,
)
from protean.upgrade_rewrite.field_roles import GENERATING, STORED
from protean.upgrade_rewrite.findings import guide
from protean.upgrade_rewrite.identity import IdentitySettings, identity_settings
from protean.upgrade_rewrite.indexes import indexed

# The options that a text field takes in the new form.
_TEXT_OPTIONS = {
    "choices",
    "deprecated",
    "description",
    "error_messages",
    "frozen",
    "init",
    "min_length",
    "pattern",
    "renamed_from",
    "sanitize",
    "unique",
    "validators",
}
# Old options that the new call states in another way, or that never had an effect.
_REPLACED_OPTIONS = {
    "default",
    "default_factory",
    "identifier",
    "identity_function",
    "identity_strategy",
    "identity_type",
    "max_length",
    "pickled",
    "required",
}
# Options that change the field when they are ``False``.
_KEPT_WHEN_FALSE = {"init", "sanitize"}
_GUIDE = guide("a-key-str-field-needs-a-max_length")
_REFUSED_CONSTANT = (
    "An identifier refuses a constant default, so the caller passes the value or the"
    " field takes a `default_factory`."
)
_UNSORTED = (
    "The pass cannot sort this default. When it is a function, add it as"
    " `default_factory=`. When it is a value, leave it out, because an identifier"
    " refuses a constant default."
)


@dataclass
class _Replacement:
    """The parts of the call that replaces an old field call."""

    function: str = "field"
    default: str | None = None
    notes: list[str] = field(default_factory=list)


def length_fix(
    classes: ProjectClasses, module: ModuleContext, site: FieldCall
) -> str | None:
    """Return the fix for an old identifier call that needs a length, or ``None`` for any other call.

    Raises:
        ConfigurationError: An identity value of the domain names an unset
            environment variable and gives no default.
    """
    rule = _rule_for(classes, module, site)
    return rule.fix() if rule is not None else None


def _rule_for(
    classes: ProjectClasses, module: ModuleContext, site: FieldCall
) -> _OldCall | None:
    """Return the rule that reads ``site``, or ``None`` for a call the rule cannot read."""
    if site.cls is None or site.kind not in {*IDENTITY_FIELDS, "String", "Text"}:
        return None
    arguments = bound_arguments(site.kind, site.call)
    written = len(site.call.args) + len(site.call.keywords)
    if arguments is None or len(arguments) != written:
        return None
    if _given(arguments, "max_length") is not None:
        return None
    if "default" in arguments and _given(arguments, "default_factory") is not None:
        return None
    flag = arguments.get("identifier")
    if flag is not None and not is_false(flag) and not _is_true(flag):
        return None
    form = _OldIdentifier if _is_true(flag) else _OldReference
    return form(classes, ClassRef(module, site.cls), site, arguments)


class _OldCall:
    """One old field call with no length."""

    def __init__(
        self,
        classes: ProjectClasses,
        holder: ClassRef,
        site: FieldCall,
        arguments: dict[str, ast.expr],
    ) -> None:
        self.classes = classes
        self.holder = holder
        self.site = site
        self.arguments = arguments
        self.module = holder.module

    def fix(self) -> str | None:
        """Return the fix, or ``None`` when the field needs no length."""
        raise NotImplementedError

    def _unique_or_indexed(self) -> bool:
        assert self.site.target is not None
        return (
            _is_true(self.arguments.get("unique"))
            or indexed(self.classes, self.holder, self.site.target) is True
        )

    def _sorted_default(self) -> tuple[str, bool] | None:
        """Return the text of ``default=`` and whether it is a function, or ``None`` when unsettled."""
        return DefaultSorter(self.module, self.site.statement).sort(
            self.arguments["default"], None
        )

    def _text(self, replacement: _Replacement, leading: list[str]) -> str:
        """Return the fix that names the whole new call."""
        options, refused = self._options()
        arguments = [*leading, "max_length=...", *options]
        if replacement.default is not None:
            arguments.append(replacement.default)
        call = f"{replacement.function}({', '.join(arguments)})"
        fix = [f"Left unchanged: write `{call}` on a `str` annotation."]
        fix.append("Choose the length, because a text key needs one.")
        fix.extend(replacement.notes)
        if refused:
            names = ", ".join(f"`{name}`" for name in refused)
            fix.append(f"The new call leaves out {names}, which it does not take.")
        if self.site.kind == "String":
            fix.append("The stored column holds 255 characters on the old form.")
        return " ".join([*fix, _GUIDE])

    def _options(self) -> tuple[list[str], list[str]]:
        """Return the options that the new call keeps, and the names of those it refuses."""
        kept, refused = [], []
        for name, value in self.arguments.items():
            states_false = name in _KEPT_WHEN_FALSE and _is_literal_false(value)
            if name in _REPLACED_OPTIONS or (is_false(value) and not states_false):
                continue
            text = self._option_text(name, value) if self._takes(name) else None
            if text is None:
                refused.append(name)
            else:
                kept.append(f"{name}={text}")
        return kept, refused

    def _takes(self, name: str) -> bool:
        """Return whether the new call takes the option ``name`` on this class."""
        if name == "unique" and not _is_true(self.arguments.get("identifier")):
            return not self.classes.refuses_unique(self.holder)
        return name in _TEXT_OPTIONS

    def _option_text(self, name: str, value: ast.expr) -> str | None:
        """Return the new value of an option, or ``None`` for one the new call refuses."""
        segment = self.module.source.segment
        if name == "error_messages":
            return error_messages_text(self.module, value)[0]
        if name != "choices":
            return segment(value)
        if not isinstance(value, (ast.List, ast.Tuple)):
            return None
        return f"[{', '.join(segment(each) for each in value.elts)}]"


class _OldIdentifier(_OldCall):
    """An old call with ``identifier=True``."""

    @override
    def fix(self) -> str | None:
        kind = self.classes.kind(self.holder)
        if kind is None or kind == "ValueObject":
            return None
        if not _stored(self.classes, self.holder, kind) and not (
            kind == "Projection" and self._unique_or_indexed()
        ):
            return None
        if self.site.kind not in IDENTITY_FIELDS:
            return self._text(self._own_value(None, None), ["identifier=True"])
        settings = identity_settings(
            self.classes.project,
            self.classes.project.resolved(self.module.source.path),
        )
        own = self._own_settings(settings) if settings is not None else None
        if own is None or own.type != "string":
            return None
        if own.strategy != "function" and not self._states_default():
            return None
        replacement = self._own_value(settings, own)
        if replacement.default is None and self._domain_makes(settings, own, kind):
            replacement.function = "auto"
        return self._text(replacement, ["identifier=True"])

    def _own_settings(self, settings: IdentitySettings) -> IdentitySettings | None:
        """Return the settings of this field, or ``None`` when the source does not settle them."""
        found = []
        for name, domain_value in (
            ("identity_strategy", settings.strategy),
            ("identity_type", settings.type),
        ):
            value = _given(self.arguments, name)
            if value is None:
                found.append(domain_value)
            elif isinstance(value, ast.Constant) and isinstance(value.value, str):
                found.append(value.value)
            else:
                return None
        return IdentitySettings(*found)

    def _states_default(self) -> bool:
        return (
            "default" in self.arguments
            or _given(self.arguments, "default_factory") is not None
        )

    def _domain_makes(
        self,
        settings: IdentitySettings | None,
        own: IdentitySettings,
        kind: str,
    ) -> bool:
        """Return whether the domain's own function makes the value."""
        return (
            own == settings
            and own.strategy == "function"
            and kind in GENERATING
            and not self._states_default()
        )

    def _own_value(
        self, settings: IdentitySettings | None, own: IdentitySettings | None
    ) -> _Replacement:
        """Return the default of the new call, with what the author must know about it."""
        replacement = _Replacement()
        function = _given(self.arguments, "identity_function")
        if self._states_default():
            self._set_default(replacement)
        elif own is not None and own.strategy == "function":
            if function is not None:
                constant = isinstance(function, ast.Constant)
                text = "..." if constant else self.module.source.segment(function)
                replacement.default = f"default_factory={text}"
            elif own != settings:
                replacement.default = "default_factory=..."
        if replacement.default is None and _is_literal_false(
            self.arguments.get("init")
        ):
            self._fill_hidden(replacement, settings, own)
        return replacement

    def _set_default(self, replacement: _Replacement) -> None:
        factory = _given(self.arguments, "default_factory")
        if factory is not None:
            text = self.module.source.segment(factory)
            replacement.default = f"default_factory={text}"
            return
        found = self._sorted_default()
        if found is None:
            replacement.notes.append(_UNSORTED)
        elif found[1]:
            replacement.default = f"default_factory={found[0]}"
        else:
            replacement.notes.append(_REFUSED_CONSTANT)

    def _fill_hidden(
        self,
        replacement: _Replacement,
        settings: IdentitySettings | None,
        own: IdentitySettings | None,
    ) -> None:
        """Give an ``init=False`` identifier a factory when nothing else fills it."""
        kind = self.classes.kind(self.holder) or ""
        if own is None or not self._domain_makes(settings, own, kind):
            replacement.default = "default_factory=..."


class _OldReference(_OldCall):
    """An old ``Identifier`` with no ``identifier=True``."""

    @override
    def fix(self) -> str | None:
        choices = _given(self.arguments, "choices")
        if self.site.kind != "Identifier" or (
            choices is not None and not isinstance(choices, (ast.List, ast.Tuple))
        ):
            return None
        if not self._unique_or_indexed():
            return None
        return self._text(self._own_value(), [])

    def _own_value(self) -> _Replacement:
        replacement = _Replacement()
        factory = _given(self.arguments, "default_factory")
        if factory is not None:
            text = self.module.source.segment(factory)
            replacement.default = f"default_factory={text}"
        elif _given(self.arguments, "default") is not None:
            self._set_default(replacement)
        elif not _is_true(self.arguments.get("required")):
            replacement.notes.append(
                "The old field accepts `None`, so annotate it `str | None` and add"
                " `default=None`."
            )
        return replacement

    def _set_default(self, replacement: _Replacement) -> None:
        found = self._sorted_default()
        if found is None:
            replacement.notes.append(
                "The pass cannot sort this default. Choose `default=` for a value or"
                " `default_factory=` for a function."
            )
            return
        name = "default_factory" if found[1] else "default"
        replacement.default = f"{name}={found[0]}"


# --- the new form ------------------------------------------------------------


def new_identifiers(
    classes: ProjectClasses, module: ModuleContext
) -> Iterator[tuple[ast.AnnAssign, str]]:
    """Yield each new-form ``str`` identifier that needs a length, with its fix.

    Raises:
        ConfigurationError: An ``auto()`` identifier needs an identity value of the
            domain, and the value names an unset environment variable.
    """
    for cls in ast.walk(module.source.tree):
        if not isinstance(cls, ast.ClassDef):
            continue
        for statement in cls.body:
            if isinstance(statement, ast.AnnAssign):
                fix = _new_fix(classes, ClassRef(module, cls), statement)
                if fix is not None:
                    yield statement, fix


def _new_fix(
    classes: ProjectClasses, holder: ClassRef, statement: ast.AnnAssign
) -> str | None:
    module, call = holder.module, statement.value
    if not isinstance(call, ast.Call):
        return None
    function = resolve_new(module, call.func)
    if function not in {"auto", "field"} or declared_name(statement) is None:
        return None
    arguments = bound_arguments(function, call)
    if (
        arguments is None
        or not _is_true(arguments.get("identifier"))
        or _given(arguments, "max_length") is not None
        or not names_text(classes, module, statement.annotation, statement)
    ):
        return None
    kind = classes.kind(holder)
    if kind is None or not _stored(classes, holder, kind):
        return None
    if function == "auto":
        path = classes.project.resolved(module.source.path)
        settings = identity_settings(classes.project, path)
        if settings is None or settings.strategy != "function":
            return None
    options = [
        f"{name}={module.source.segment(value)}"
        for name, value in arguments.items()
        if name not in {"identifier", "max_length"}
    ]
    written = ", ".join(["identifier=True", "max_length=...", *options])
    return (
        f"Left unchanged: write `{function}({written})`. Choose the length, because a"
        f" text key needs one. {_GUIDE}"
    )


# --- shared ------------------------------------------------------------------


def _stored(classes: ProjectClasses, holder: ClassRef, kind: str) -> bool:
    """Return whether the identifier of ``holder`` is a column of a database."""
    if kind not in STORED:
        return False
    elements = classes.elements(holder.module)
    return kind != "Projection" or not elements.sets(holder.cls, "cache")


def _given(arguments: dict[str, ast.expr], name: str) -> ast.expr | None:
    """Return the value of ``name``, or ``None`` when it is absent or ``None``."""
    value = arguments.get(name)
    if isinstance(value, ast.Constant) and value.value is None:
        return None
    return value


def _is_true(expression: ast.expr | None) -> bool:
    return isinstance(expression, ast.Constant) and expression.value is True


def _is_literal_false(expression: ast.expr | None) -> bool:
    return isinstance(expression, ast.Constant) and expression.value is False
