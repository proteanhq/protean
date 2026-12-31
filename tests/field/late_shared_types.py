"""Build a module whose classes come before or after its ``type`` statements."""

import re
import sys
from collections.abc import Callable
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import FunctionType, ModuleType, new_class
from typing import Annotated, Final

from annotated_types import Gt, MinLen

TYPES_FILE = Path(__file__).with_name("shared_type_names.py")


def build_module(
    name: str, add_classes: Callable[[ModuleType], None], *, late: bool
) -> ModuleType:
    """Return a new module that holds the names of ``shared_type_names.py`` and the classes.

    ``add_classes`` runs before the ``type`` statements when ``late`` is set.
    """
    module = ModuleType(name)
    # Protean and Pydantic read a class's names from ``sys.modules``.
    sys.modules[name] = module
    vars(module).update(
        Annotated=Annotated, Callable=Callable, Final=Final, Gt=Gt, MinLen=MinLen
    )
    if late:
        add_classes(module)
    SourceFileLoader(name, str(TYPES_FILE)).exec_module(module)
    if not late:
        add_classes(module)
    return module


def add_class(module, name, base, fields=None, keywords=None, **values):
    """Create a class in ``module`` with string annotations, and return it.

    ``fields`` maps a field name to ``(annotation,)`` or ``(annotation, default)``.
    A function as the default is called, so each class gets its own ``field()``.
    ``keywords`` are the class keywords, such as ``part_of``.
    ``values`` are assignments with no annotation.
    """
    fields = fields or {}
    body = {
        "__module__": module.__name__,
        "__qualname__": name,
        "__annotations__": {key: held[0] for key, held in fields.items()},
    }
    for key, held in fields.items():
        if len(held) == 2:
            default = held[1]
            body[key] = default() if isinstance(default, FunctionType) else default
    bases = base if isinstance(base, tuple) else (base,)
    cls = new_class(
        name, bases, keywords, exec_body=lambda ns: ns.update(body, **values)
    )
    setattr(module, name, cls)
    return cls


def spec_of(cls, name):
    """Return every attribute of the field's spec, with each shared type as its name."""
    held = dict(vars(cls.__protean_field_meta__[name]))
    for key in ("_shared_alias", "_content_shared_alias"):
        held[key] = getattr(held[key], "__name__", None)
    return _text(held)


def info_of(cls, name):
    """Return the type, default and metadata of the field's Pydantic field."""
    info = cls.model_fields[name]
    return _text((info.annotation, info.default, info.metadata))


def _text(value):
    return re.sub(r" at 0x[0-9a-f]+", "", without_module(repr(value)))


def without_module(text):
    """Return ``text`` with one name for the early and the late module."""
    return re.sub(r"\b(early|late)_module\b", "module", text)
