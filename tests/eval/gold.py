"""Build a task's gold project from its spec.

The gold uses the scaffold path that the eval measures against. ``protean new``
creates the project. ``protean add aggregate <Name>`` then adds each aggregate in
the spec. The deterministic approach therefore scores 1.0 against the gold. Any
lower score marks a bug in the scorer.

``protean new`` runs with ``include_example=false``. The template's example slice
holds elements the task never asks for, and they would pad the score's
denominator.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tests.eval.discovery import stripped_env
from tests.eval.ir_probe import build_ir
from tests.eval.spec import TaskSpec

__all__ = ["GoldProject", "build_gold"]

# ``protean new`` runs copier. ``protean add`` writes a slice. Neither command runs
# a test suite, so a plain wait with a timeout is enough.
_SCAFFOLD_TIMEOUT_SECONDS = 180


@dataclass(frozen=True)
class GoldProject:
    """Gold project on disk and its IR.

    ``compare`` runs ``protean verify`` over ``root`` for the deterministic
    approach. The scorer
    compares a produced project's IR against ``ir``.
    """

    root: Path
    ir: dict[str, Any]


def _run_protean(args: list[str], *, cwd: Path | None = None) -> None:
    """Run ``protean <args>`` and raise ``RuntimeError`` when it exits non-zero.

    The message carries the stderr tail. The gold is the oracle, so a failed
    scaffold stops the run instead of scoring low.
    """
    process = subprocess.run(
        [sys.executable, "-m", "protean", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        errors="replace",
        env=stripped_env(),
        timeout=_SCAFFOLD_TIMEOUT_SECONDS,
        check=False,
    )
    if process.returncode != 0:
        tail = " / ".join(process.stderr.strip().splitlines()[-5:])
        raise RuntimeError(
            f"protean {' '.join(args)} failed (exit {process.returncode}): {tail}"
        )


def build_gold(spec: TaskSpec, dest: Path | str) -> GoldProject:
    """Scaffold the gold project for *spec* under *dest* and return it with its IR.

    The project stays at ``dest/<project_name>`` so the caller can verify it.
    """
    dest_path = Path(dest)
    _run_protean(
        [
            "new",
            spec.project_name,
            "-o",
            str(dest_path),
            "--defaults",
            "--skip-setup",
            "--data",
            "include_example=false",
        ]
    )
    root = dest_path / spec.project_name
    for aggregate in spec.aggregates:
        _run_protean(["add", "aggregate", aggregate, "-p", str(root)])
    return GoldProject(root=root, ir=build_ir(root))
