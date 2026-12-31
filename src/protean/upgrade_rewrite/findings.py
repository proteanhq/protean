"""The finding codes and titles of the old-form checks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from protean.upgrade import UpgradeFinding

OLD_DECORATOR = "OLD_DECORATOR"
OLD_KIND_CALL = "OLD_KIND_CALL"
OLD_BASE_NAME = "OLD_BASE_NAME"
OLD_REGISTER_OPTIONS = "OLD_REGISTER_OPTIONS"
OLD_REGISTER_IN_FOLDER = "OLD_REGISTER_IN_FOLDER"
OLD_REGISTER_DATABASE_MODEL = "OLD_REGISTER_DATABASE_MODEL"
OLD_FIELD_FUNCTION = "OLD_FIELD_FUNCTION"
OLD_FIELD_IMPORT = "OLD_FIELD_IMPORT"
OLD_COMPUTED_FIELD = "OLD_COMPUTED_FIELD"
OLD_CHILD_METHOD = "OLD_CHILD_METHOD"
OLD_VALUE_OBJECT_FROM_ENTITY = "OLD_VALUE_OBJECT_FROM_ENTITY"
CHILD_LOOKUP_RETURNS_FIRST = "CHILD_LOOKUP_RETURNS_FIRST"
CHILD_REMOVE_RAISES_IF_ABSENT = "CHILD_REMOVE_RAISES_IF_ABSENT"
FIELD_LENGTH_LIMIT_DROPPED = "FIELD_LENGTH_LIMIT_DROPPED"
FIELD_REFUSES_EMPTY = "FIELD_REFUSES_EMPTY"
FIELD_HOLDS_ENUM_MEMBER = "FIELD_HOLDS_ENUM_MEMBER"
FIELD_NO_LONGER_GENERATED = "FIELD_NO_LONGER_GENERATED"
FIELD_HOLDS_UUID = "FIELD_HOLDS_UUID"
FIELD_HOLDS_INT = "FIELD_HOLDS_INT"
FIELD_GENERATOR_CHANGED = "FIELD_GENERATOR_CHANGED"
FIELD_MAY_HOLD_IDENTITY = "FIELD_MAY_HOLD_IDENTITY"
FIELD_TIME_FROM_EVENTS = "FIELD_TIME_FROM_EVENTS"
FIELD_TIME_NOW_FILLED = "FIELD_TIME_NOW_FILLED"
REFERENCE_ATTRIBUTE_REMOVED = "REFERENCE_ATTRIBUTE_REMOVED"
CUSTOM_OPTION_MISSING = "CUSTOM_OPTION_MISSING"
SERIALIZER_RETURN_UNANNOTATED = "SERIALIZER_RETURN_UNANNOTATED"
CONVERTER_ON_LEGAL_TYPE = "CONVERTER_ON_LEGAL_TYPE"
SERIALIZER_FORM_CHANGED = "SERIALIZER_FORM_CHANGED"
CUSTOM_VALUE_OBJECT_EMBEDDED = "CUSTOM_VALUE_OBJECT_EMBEDDED"
INCREMENT_REMOVED = "INCREMENT_REMOVED"
IDENTIFIER_NEEDS_MAX_LENGTH = "IDENTIFIER_NEEDS_MAX_LENGTH"
DEFAULTS_HOOK_REMOVED = "DEFAULTS_HOOK_REMOVED"
FLATTENED_VALUE_OBJECT_NAME = "FLATTENED_VALUE_OBJECT_NAME"
POSITIONAL_CONSTRUCTION = "POSITIONAL_CONSTRUCTION"
DICT_FOR_OBJECT = "DICT_FOR_OBJECT"
STORED_NAME_QUERY_KEY = "STORED_NAME_QUERY_KEY"
ASSOCIATION_NAME_QUERY_KEY = "ASSOCIATION_NAME_QUERY_KEY"
EVENT_SOURCED_FIELD_NOT_APPLIED = "EVENT_SOURCED_FIELD_NOT_APPLIED"
OLD_REFERENCED_AS = "OLD_REFERENCED_AS"
OLD_ELEMENT_SCHEMA_NAME = "OLD_ELEMENT_SCHEMA_NAME"
OLD_ELEMENT_RAW_INDEX = "OLD_ELEMENT_RAW_INDEX"
MODEL_RENAME_NEEDS_DATABASE_TYPE = "MODEL_RENAME_NEEDS_DATABASE_TYPE"
MODEL_STRING_ATTRIBUTE_RENAMES = "MODEL_STRING_ATTRIBUTE_RENAMES"
DATABASE_MODEL_CLASS_MISSING = "DATABASE_MODEL_CLASS_MISSING"
SYNTAX_ERROR = "SYNTAX_ERROR"
UNREADABLE_PATH = "UNREADABLE_PATH"

TITLES = {
    OLD_DECORATOR: "Element declared with a removed decorator",
    OLD_KIND_CALL: "Element registered by calling a removed decorator method",
    OLD_BASE_NAME: "Removed `Base*` name in use",
    OLD_REGISTER_OPTIONS: "Element options passed to `register()`",
    OLD_REGISTER_IN_FOLDER: (
        "Element registered with `register()` inside its domain's folder"
    ),
    OLD_REGISTER_DATABASE_MODEL: (
        "Database model registered with the removed `register_database_model()`"
    ),
    OLD_FIELD_FUNCTION: "Field declared with a legacy field function",
    OLD_FIELD_IMPORT: "Removed field name still imported or used",
    OLD_COMPUTED_FIELD: "Computed value declared with Pydantic's `@computed_field`",
    OLD_CHILD_METHOD: "Call to a removed child list method",
    OLD_VALUE_OBJECT_FROM_ENTITY: "Value object derived from an entity",
    CHILD_LOOKUP_RETURNS_FIRST: "Lookup returns the first of several matches",
    CHILD_REMOVE_RAISES_IF_ABSENT: "Remove raises for a child not in the list",
    FIELD_LENGTH_LIMIT_DROPPED: "String field loses the limit of 255 characters",
    FIELD_REFUSES_EMPTY: "Field now refuses an empty value",
    FIELD_HOLDS_ENUM_MEMBER: "Field now holds the Enum member",
    FIELD_NO_LONGER_GENERATED: "Identifier no longer generates a value",
    FIELD_HOLDS_UUID: "Field now holds a UUID object",
    FIELD_HOLDS_INT: "Field now holds an int",
    FIELD_GENERATOR_CHANGED: (
        "Field now generates from the domain's identity settings"
    ),
    FIELD_MAY_HOLD_IDENTITY: "Field may hold another aggregate's identity",
    FIELD_TIME_FROM_EVENTS: "Time field now set from events",
    FIELD_TIME_NOW_FILLED: "Time field now filled at construction",
    REFERENCE_ATTRIBUTE_REMOVED: "Reference attribute and keyword removed",
    CUSTOM_OPTION_MISSING: "Custom type lacks a converter or a serializer",
    SERIALIZER_RETURN_UNANNOTATED: "Serializer has no return annotation",
    CONVERTER_ON_LEGAL_TYPE: "Converter or serializer on a type that needs neither",
    SERIALIZER_FORM_CHANGED: "Stored value now comes from the serializer",
    CUSTOM_VALUE_OBJECT_EMBEDDED: "Value object field now stored embedded",
    INCREMENT_REMOVED: "Database-assigned identifier",
    IDENTIFIER_NEEDS_MAX_LENGTH: "Text identifier with no length",
    DEFAULTS_HOOK_REMOVED: "`defaults` method that Protean no longer calls",
    FLATTENED_VALUE_OBJECT_NAME: "Flattened value object name",
    POSITIONAL_CONSTRUCTION: "Positional argument to a domain element",
    DICT_FOR_OBJECT: "Dict passed for an object",
    STORED_NAME_QUERY_KEY: "Stored name used as a query key",
    ASSOCIATION_NAME_QUERY_KEY: "Link queried by its association name",
    EVENT_SOURCED_FIELD_NOT_APPLIED: (
        "Field that no event sets on an event-sourced aggregate"
    ),
    OLD_REFERENCED_AS: "Stored name declared on a field",
    OLD_ELEMENT_SCHEMA_NAME: "Table name declared on a domain element",
    OLD_ELEMENT_RAW_INDEX: "Raw SQL index declared on a domain element",
    MODEL_RENAME_NEEDS_DATABASE_TYPE: "Rename declared on a model with no database type",
    MODEL_STRING_ATTRIBUTE_RENAMES: (
        "String attribute on a database model now renames a field"
    ),
    DATABASE_MODEL_CLASS_MISSING: "Database class names no model class",
    SYNTAX_ERROR: "File that Python cannot parse",
    UNREADABLE_PATH: "File or folder that the command cannot read",
}

SYNTAX_ERROR_REMEDIATION = "Fix the syntax error, then run `protean upgrade` again."
UNREADABLE_REMEDIATION = "Make the path readable, then run `protean upgrade` again."

_MIGRATION_GUIDE = "https://docs.proteanhq.com/guides/migration/v0-19/"

# The codes whose text line prints the message in ``detail`` in place of the fix.
_MESSAGE_CODES = (SYNTAX_ERROR, UNREADABLE_PATH)

_LINE_BREAK = re.compile(r"(?:\r\n|\r|\n)[ \t]*")


@dataclass(frozen=True)
class OldForm:
    """One old form in a file: the finding, and whether the rewrite leaves it."""

    finding: UpgradeFinding
    left: bool
    behaviour: bool = False
    # The finding stays in the report when the file keeps its old text because the
    # rewritten text failed the compile check.
    unwritten: bool = False

    @property
    def is_old_form(self) -> bool:
        """Return whether the finding is an old form, not a behaviour note or file error."""
        return not self.behaviour and self.finding.code not in _MESSAGE_CODES

    @property
    def line(self) -> str:
        """Return the text line ``<file>:<line>: <CODE> <fix>``."""
        f = self.finding
        fix = f.detail if f.code in _MESSAGE_CODES else f.remediation
        return f"{f.element}: {f.code} {_LINE_BREAK.sub(' ', fix)}"


def display_path(path: Path) -> str:
    """Return ``path`` relative to the working directory, or absolute outside it."""
    absolute = path.absolute()
    try:
        return str(absolute.relative_to(Path.cwd()))
    except ValueError:
        return str(absolute)


def guide(anchor: str) -> str:
    """Return the sentence that names an entry of the migration guide."""
    return f"See {_MIGRATION_GUIDE}#{anchor}"


def old_form(
    code: str,
    path: Path,
    line: int,
    *,
    detail: str,
    remediation: str,
    left: bool = False,
    behaviour: bool = False,
    unwritten: bool = False,
    level: str = "warning",
) -> OldForm:
    """Return the finding for an old form at ``line`` of ``path``."""
    return OldForm(
        UpgradeFinding(
            code=code,
            level=level,
            title=TITLES[code],
            detail=detail,
            remediation=remediation,
            element=f"{display_path(path)}:{line}",
        ),
        left=left,
        behaviour=behaviour,
        unwritten=unwritten,
    )


def syntax_error(path: Path, exc: SyntaxError) -> OldForm:
    """Return the finding for a file that Python cannot parse."""
    return old_form(
        SYNTAX_ERROR,
        path,
        exc.lineno or 1,
        detail=exc.msg or str(exc),
        remediation=SYNTAX_ERROR_REMEDIATION,
        left=True,
    )


def unreadable(path: Path, exc: OSError, *, folder: bool = False) -> OldForm:
    """Return the finding for a file or folder that the command cannot read.

    A folder has no line, so its ``element`` is the path alone.
    """
    form = old_form(
        UNREADABLE_PATH,
        path,
        1,
        detail=exc.strerror or str(exc),
        remediation=UNREADABLE_REMEDIATION,
        left=True,
    )
    if folder:
        form.finding.element = display_path(path)
    return form
