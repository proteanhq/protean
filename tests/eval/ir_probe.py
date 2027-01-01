"""Read a produced project's IR by running ``protean ir show`` in a subprocess.

The subprocess uses the same isolation as :func:`tests.eval.tools.run_verify`. It
keeps the import of a produced project, which a model may have written, out of
the test interpreter. It strips the same environment variables. It discovers the
domain the same way. The IR therefore depends only on the project's files.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from tests.eval.discovery import discover_domain_arg, stripped_env

__all__ = ["build_ir"]

# ``ir show`` imports the produced domain. A model-generated domain can hang on
# import. The command runs no test suite and spawns no child processes. A plain
# wait with a timeout is therefore enough.
_IR_TIMEOUT_SECONDS = 120


def build_ir(root: Path | str) -> dict[str, Any]:
    """Return the parsed IR of the project at *root*, or ``{}`` when none can be read.

    A project with no discoverable ``domain.py``, a domain that will not import, a
    non-zero exit, a timeout, and output with no JSON object all return ``{}``.
    The scorer then reports zero recovered elements instead of crashing.
    """
    root_path = Path(root)
    domain_arg = discover_domain_arg(root_path)
    if domain_arg is None:
        # ``discover_domain_arg`` returns None for a root ``domain.py`` too. This
        # function always passes ``-d``, so it names that file here.
        if (root_path / "domain.py").is_file():
            domain_arg = "domain.py"
        else:
            return {}

    # `-P` keeps the produced project off this interpreter's module search path.
    # A generated `protean.py` at the root then cannot shadow the framework CLI.
    # ``run_verify`` does the same. `--canonical` drops the `generated_at`
    # timestamp, so the output is the same on every run. The scorer reads only
    # stable structural fields (class names, field names) with or without it.
    args = [
        sys.executable,
        "-P",
        "-m",
        "protean",
        "ir",
        "show",
        "-d",
        domain_arg,
        "--format",
        "json",
        "--canonical",
    ]
    try:
        process = subprocess.run(
            args,
            cwd=root_path,
            capture_output=True,
            text=True,
            errors="replace",
            env=stripped_env(),
            timeout=_IR_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {}
    if process.returncode != 0:
        return {}
    return _decode_ir(process.stdout)


def _decode_ir(stdout: str) -> dict[str, Any]:
    """Return the IR object from *stdout*, skipping stray output around it.

    A produced domain can print before the IR (an import log) or after it (an
    ``atexit`` hook, a ``__del__``, a shutdown line). The IR is the last top-level
    JSON object with an ``elements`` key. With no such object the last object is
    returned, and ``{}`` when *stdout* holds no JSON object.
    """
    decoder = json.JSONDecoder()
    objects: list[dict[str, Any]] = []
    index = stdout.find("{")
    while index != -1:
        try:
            # Each decode starts at "{", so a successful decode is always an object.
            candidate, end = decoder.raw_decode(stdout, index)
        except json.JSONDecodeError:
            index = stdout.find("{", index + 1)
            continue
        objects.append(candidate)
        index = stdout.find("{", max(end, index + 1))
    for candidate in reversed(objects):
        if "elements" in candidate:
            return candidate
    return objects[-1] if objects else {}
