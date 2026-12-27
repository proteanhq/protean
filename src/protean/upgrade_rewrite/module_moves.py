"""Hold the edits that move stored names into database models, module by module."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field


@dataclass
class MoveFinding:
    """One option of an element that moves to a database model, or stays."""

    code: str
    node: ast.expr | ast.keyword
    remediation: str
    left: bool


@dataclass
class ModuleMoves:
    """What the class-form pass writes in one module to move stored names."""

    # The new text of an option, or ``None`` for one the rewrite drops.
    replaced: dict[ast.keyword, str | None] = field(default_factory=dict)
    # The options a class statement gains.
    added: dict[ast.ClassDef, list[str]] = field(default_factory=dict)
    # The lines the body of an existing model gains.
    lines: dict[ast.ClassDef, list[str]] = field(default_factory=dict)
    # The text that goes after a statement: new models and their ``register()`` calls.
    after: dict[ast.stmt, list[str]] = field(default_factory=dict)
    # The names the new text takes from ``protean``.
    names: set[str] = field(default_factory=set)
    # The new text calls ``sa.Column`` and the module does not import SQLAlchemy.
    alias: bool = False
    found: list[MoveFinding] = field(default_factory=list)
