"""Shared assertion for the CLI ``--json`` result-envelope tests.

The leading underscore keeps pytest from collecting this module as a test file.
"""

from __future__ import annotations

import json
from typing import Any

from jsonschema import validate

from protean.cli.result import load_envelope_schema

_SCHEMA = load_envelope_schema()


def assert_envelope(stdout: str) -> dict[str, Any]:
    """Return ``stdout`` decoded as one envelope object that validates against the schema.

    A leaked log line before the object, or a second object after it, fails here.
    """
    decoder = json.JSONDecoder()
    obj, end = decoder.raw_decode(stdout.lstrip())
    assert stdout.lstrip()[end:].strip() == "", (
        f"stdout carried more than one JSON object:\n{stdout!r}"
    )
    assert isinstance(obj, dict), f"stdout was not a JSON object: {stdout!r}"
    validate(obj, _SCHEMA)
    return obj
