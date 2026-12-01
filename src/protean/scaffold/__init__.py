"""Create a Protean project, and plan, preview and apply changes to it.

Importing the package has no side effects.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from protean.scaffold.add_plan import (
    SUPPORTED_ELEMENT_TYPES,
    AddPlanError,
    plan_add_slice,
)
from protean.scaffold.apply import ApplyError, apply_plan
from protean.scaffold.change_plan import (
    OWNERSHIP_GENERATED,
    OWNERSHIP_HAND_OWNED,
    PLAN_VERSION,
    ChangePlan,
    ConfigOperation,
    CreateFileOperation,
    EditFileOperation,
    Operation,
)
from protean.scaffold.create_project import create_project
from protean.scaffold.model_parser import (
    ModelEmitError,
    ModelParseError,
    emit_model,
    parse_model,
)
from protean.scaffold.preview import render_preview
from protean.scaffold.slice_generator import (
    IRField,
    SliceElement,
    SliceFragment,
    SliceGeneratorError,
    SliceProjector,
    generate_slice_plan,
)

__all__ = [
    "OWNERSHIP_GENERATED",
    "OWNERSHIP_HAND_OWNED",
    "PLAN_VERSION",
    "SCHEMA_PATH",
    "SCHEMA_VERSION",
    "SUPPORTED_ELEMENT_TYPES",
    "AddPlanError",
    "ApplyError",
    "ChangePlan",
    "ConfigOperation",
    "CreateFileOperation",
    "EditFileOperation",
    "IRField",
    "ModelEmitError",
    "ModelParseError",
    "Operation",
    "SliceElement",
    "SliceFragment",
    "SliceGeneratorError",
    "SliceProjector",
    "apply_plan",
    "create_project",
    "emit_model",
    "generate_slice_plan",
    "load_schema",
    "parse_model",
    "plan_add_slice",
    "render_preview",
]

# The JSON Schema describes the serialized plan, so it shares the plan's version.
SCHEMA_VERSION = PLAN_VERSION

_SCAFFOLD_DIR = Path(__file__).parent
SCHEMA_PATH = _SCAFFOLD_DIR / "schema" / f"v{SCHEMA_VERSION}" / "schema.json"


def load_schema() -> dict[str, Any]:
    """Return the JSON Schema that a serialized ``ChangePlan`` validates against."""
    # ``json.loads`` returns ``Any``, so the annotated local gives mypy the
    # declared return type.
    schema: dict[str, Any] = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return schema
