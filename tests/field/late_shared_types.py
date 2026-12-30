"""Build one module twice, with its ``type`` statements above and below its classes."""

import re
import sys
from types import ModuleType

IMPORTS = """
from __future__ import annotations
from typing import Annotated
from enum import Enum
from pydantic import Field
from protean import Aggregate, Entity, Event, ValueObject
from protean.fields import auto, field
"""


def build_module(name: str, types: str, classes: str, *, late: bool) -> ModuleType:
    """Run ``classes`` in a new module named ``name``, before ``types`` when ``late`` is set."""
    module = ModuleType(name)
    # Protean and Pydantic read a class's names from ``sys.modules``.
    sys.modules[name] = module
    parts = (classes, types) if late else (types, classes)
    # One code block, so the ``__future__`` import covers the classes.
    exec(compile("\n".join([IMPORTS, *parts]), name, "exec"), vars(module))
    return module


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
