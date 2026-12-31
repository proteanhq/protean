"""Run ``protean upgrade`` on modules built from case files, and read what it did."""

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from textwrap import indent

from tests.support.upgrade_roles import upgrade

SCRIPTS = Path(__file__).parent / "upgrade_trees" / "scripts"


@dataclass
class Result:
    """What ``--check`` listed for a project, and the text of each module after the rewrite."""

    before: dict[str, str]
    after: dict[str, str]
    findings: list[dict[str, str]]
    exit_code: int
    output: str

    def at(self, line: str, module: str = "shop.py") -> dict[str, str]:
        """Return the fix by code at the one source line that starts with ``line``."""
        numbers = [
            number
            for number, text in enumerate(self.before[module].splitlines(), 1)
            if text.strip().startswith(line)
        ]
        assert len(numbers) == 1, (line, numbers)
        found = [
            entry
            for entry in self.findings
            if entry["element"].endswith(f"/{module}:{numbers[0]}")
        ]
        codes = {entry["code"]: entry["remediation"] for entry in found}
        assert len(codes) == len(found), found
        return codes

    def has(self, line: str, module: str = "shop.py") -> bool:
        """Return whether a line of the rewritten module reads ``line``."""
        return line in [text.strip() for text in self.after[module].splitlines()]

    def left(self, line: str, module: str = "shop.py") -> str:
        """Return the reason at ``line``, which must be unchanged and listed once.

        A stored name on the line is listed as left too.
        The class form can still rename ``ValueObject`` on it to the import's alias.
        """
        found = self.at(line, module)
        stored_name = found.pop("OLD_REFERENCED_AS", "Left unchanged: ")
        assert stored_name.startswith("Left unchanged: ")
        assert set(found) == {"OLD_FIELD_FUNCTION"}
        original = [
            text.strip()
            for text in self.before[module].splitlines()
            if text.strip().startswith(line)
        ]
        kept = [original[0], original[0].replace("ValueObject", "EmbeddedValueObject")]
        assert any(self.has(text, module) for text in kept), self.after[module]
        reason = found["OLD_FIELD_FUNCTION"]
        assert reason.startswith("Left unchanged: ")
        return reason


def write(root: Path, modules: dict[str, str], config: str | None) -> None:
    root.mkdir()
    (root / "pyproject.toml").touch()
    if config is not None:
        (root / "domain.toml").write_text(config)
    for name, text in modules.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def run(
    tmp_path: Path, modules: dict[str, str], config: str | None = None, only: str = ""
) -> Result:
    root = tmp_path / "project"
    write(root, modules, config)
    target = root / only if only else root
    check = upgrade("--check", target, "--format", "json")
    assert check.stdout, check.exception
    unchanged = {name: (root / name).read_text() for name in modules}
    assert unchanged == modules
    result = upgrade(target)
    after = {name: (root / name).read_text() for name in modules}
    return Result(
        modules, after, json.loads(check.stdout), result.exit_code, result.stdout
    )


def case(path: Path, **slots: str) -> str:
    """Return a case module with each ``slot = "<name>"`` line replaced by its statements.

    An empty text removes the line.
    """
    text = path.read_text()
    for slot, statements in slots.items():
        found = re.findall(rf'^( *)slot = "{slot}"\n', text, re.MULTILINE)
        assert len(found) == 1, (path, slot)
        filled = indent(f"{statements}\n", found[0]) if statements else ""
        text = text.replace(f'{found[0]}slot = "{slot}"\n', filled)
    assert "slot = " not in text, path
    return text


def python(script: str, *args: object) -> str:
    """Run a support script in a fresh process and return what it prints."""
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / script), *(str(arg) for arg in args)],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def modules(tree: Path) -> dict[str, str]:
    return {
        str(path.relative_to(tree)): path.read_text() for path in tree.rglob("*.py")
    }
