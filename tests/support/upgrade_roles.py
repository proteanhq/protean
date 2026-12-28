"""Run ``protean upgrade`` on the ``field_roles`` modules and read what it did."""

import ast
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from typer.testing import CliRunner

from protean.cli import app

ROLES = Path(__file__).parent / "upgrade_trees" / "field_roles"
STRING = 'identity_type = "string"\n'
INTEGER = 'identity_type = "integer"\n'
UUID = 'identity_type = "uuid"\n'
FUNCTION = 'identity_strategy = "function"\n'

_runner = CliRunner()


def upgrade(*args):
    return _runner.invoke(app, ["upgrade", *(str(arg) for arg in args)])


def project(tmp_path: Path, *modules: str, config: str | None = None) -> Path:
    """Copy modules into a new folder, with ``config`` as its ``domain.toml``."""
    root = tmp_path / "project"
    root.mkdir()
    for module in modules:
        shutil.copy(ROLES / module, root / module)
    if config is not None:
        (root / "domain.toml").write_text(config)
    return root


def fields(path: Path) -> dict[str, ast.stmt]:
    """Return each statement that binds a field, by ``Class.field``, the outermost class first."""
    found = {}
    for cls in ast.walk(ast.parse(path.read_text())):
        if not isinstance(cls, ast.ClassDef):
            continue
        for statement in cls.body:
            if isinstance(statement, ast.Assign):
                target = statement.targets[0]
            elif isinstance(statement, ast.AnnAssign):
                target = statement.target
            else:
                continue
            assert isinstance(target, ast.Name)
            found.setdefault(f"{cls.name}.{target.id}", statement)
    return found


@dataclass
class Outcome:
    """The statements of one module after the rewrite, and its findings before it."""

    path: Path
    before: str
    exit_code: int
    findings: dict[str, dict[str, str]]

    @property
    def text(self) -> str:
        return self.path.read_text()

    def line(self, name: str) -> str:
        statement = fields(self.path)[name]
        segment = ast.get_source_segment(self.text, statement)
        assert segment is not None
        return segment

    def codes(self, name: str) -> set[str]:
        """Return the behaviour codes at a field. Each rewritten site also has the form code."""
        return set(self.findings[name]) - {"OLD_FIELD_FUNCTION"}

    def fix(self, name: str, code: str = "OLD_FIELD_FUNCTION") -> str:
        return self.findings[name][code]

    def left(self, name: str, code: str = "OLD_FIELD_FUNCTION") -> bool:
        """Return whether the field kept its text and its only finding, ``code``, says so."""
        original = ast.get_source_segment(self.before, self._original(name))
        return (
            self.line(name) == original
            and set(self.findings[name]) == {code}
            and self.fix(name, code).startswith("Left unchanged: ")
        )

    def _original(self, name: str) -> ast.stmt:
        cls_name, field_name = name.split(".")
        for cls in ast.walk(ast.parse(self.before)):
            if isinstance(cls, ast.ClassDef) and cls.name == cls_name:
                for statement in cls.body:
                    if (
                        isinstance(statement, ast.Assign)
                        and isinstance(statement.targets[0], ast.Name)
                        and statement.targets[0].id == field_name
                    ):
                        return statement
        raise AssertionError(name)


def run(
    tmp_path: Path, module: str, *others: str, config: str | None = None
) -> Outcome:
    """Check a module, rewrite it, and return the outcome."""
    return outcome(project(tmp_path, module, *others, config=config) / module)


def outcome(path: Path, target: Path | None = None) -> Outcome:
    """Check and rewrite ``target``, or ``path`` alone, and return the outcome of ``path``."""
    before = path.read_text()
    by_line = {statement.lineno: name for name, statement in fields(path).items()}
    check = upgrade("--check", target or path, "--format", "json")
    assert check.stdout, check.exception
    findings: dict[str, dict[str, str]] = {name: {} for name in by_line.values()}
    for entry in json.loads(check.stdout):
        file, _, line = entry["element"].rpartition(":")
        name = by_line.get(int(line))
        if Path(file) == path.resolve() and name is not None:
            at_field = findings[name]
            assert entry["code"] not in at_field, f"{name} lists {entry['code']} twice"
            at_field[entry["code"]] = entry["remediation"]
    result = upgrade(target or path)
    return Outcome(path, before, result.exit_code, findings)
