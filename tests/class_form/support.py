"""Compare a domain built with class statements to one built with decorators."""

import json
import re
from typing import Any

from protean import Domain

# A class defined inside a test function has ``<function>.<locals>.`` in its
# qualified name, and each form defines its classes in its own function.
_LOCALS = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\.<locals>\.")


def normalised(value: Any) -> Any:
    """Return *value* with each class replaced by its name, for comparison."""
    if isinstance(value, type):
        return value.__name__
    if isinstance(value, dict):
        return {key: normalised(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(normalised(item) for item in value)
    return value


def meta_of(cls: type) -> dict[str, Any]:
    return normalised(dict(cls.meta_))


def ir_of(domain: Domain) -> dict[str, Any]:
    """Return the domain's IR without the run-specific keys and local names."""
    ir = domain.to_ir()
    ir.pop("checksum")
    ir.pop("generated_at")
    return json.loads(_LOCALS.sub("", json.dumps(ir, sort_keys=True, default=str)))
