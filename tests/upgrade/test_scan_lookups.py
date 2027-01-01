import ast
import re
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from protean.upgrade_rewrite import (
    FileResult,
    field_defaults,
    field_types,
    forms,
    scan,
)
from protean.upgrade_rewrite import project as project_module
from protean.upgrade_rewrite.scope import Scope, load_project
from protean.upgrade_rewrite.source import SourceFile
from tests.support.upgrade_cases import modules, write

TREES = Path(__file__).parents[1] / "support" / "upgrade_trees"
FILES = modules(TREES / "scan_lookups")
ORDER = FILES["shop/order.py"]


def _choices(kind: str) -> list[Path]:
    found = sorted((TREES / "class_choice" / kind).glob("*.py"))
    assert found, kind
    return found


def _count_by_path(
    monkeypatch: pytest.MonkeyPatch,
    owner: object,
    name: str,
    path_of: Callable[..., Path],
) -> Counter[Path]:
    calls: Counter[Path] = Counter()
    original = getattr(owner, name)

    def counting(*args: Any, **kwargs: Any) -> Any:
        calls[path_of(*args)] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(owner, name, counting)
    return calls


def test_each_import_is_looked_up_on_the_file_system_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "project"
    write(root, FILES | {f"shop/order{n}.py": ORDER for n in range(4)}, None)
    checked = _count_by_path(
        monkeypatch, project_module.os.path, "isfile", lambda path: path
    )

    results = scan(root)

    assert all(result.forms for result in results if "order" in result.path.name)
    assert checked[root / "shop" / "domain.py"] == 1
    # An import of a package outside the project finds no file.
    assert checked[root / "protean" / "fields.py"] == 1


def test_each_module_is_read_once_for_its_forms_and_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "project"
    write(root, FILES, None)

    def source_path(first: Any, *_: Any) -> Path:
        return first.path if isinstance(first, SourceFile) else first.source.path

    readers = {
        "collect": _count_by_path(monkeypatch, forms, "_collect", source_path),
        "single_top_level_bindings": _count_by_path(
            monkeypatch, field_types, "_single_top_level_bindings", source_path
        ),
        "shared_mutable_names": _count_by_path(
            monkeypatch, field_defaults, "_shared_mutable_names", source_path
        ),
    }

    results = scan(root)

    order = next(result for result in results if result.path.name == "order.py")
    assert {form.finding.code for form in order.forms} >= {
        "OLD_DECORATOR",
        "OLD_FIELD_FUNCTION",
    }
    path = (root / "shop" / "order.py").resolve()
    assert {name: calls[path] for name, calls in readers.items()} == dict.fromkeys(
        readers, 1
    )


def test_the_domain_of_each_folder_is_looked_up_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "project"
    files = {}
    for shop in ("sales", "billing", "shipping"):
        files[f"{shop}/domain.py"] = FILES["shop/domain.py"]
        for n in range(3):
            files[f"{shop}/orders/deep/order{n}.py"] = ORDER.replace(
                "shop.domain", f"{shop}.domain"
            )
    write(root, files, None)
    checked = _count_by_path(
        monkeypatch, project_module.folders, "holds_config", lambda path: path
    )

    scan(root)

    assert checked[(root / "sales" / "orders" / "deep").resolve()] == 1
    assert max(checked.values()) == 1


def _scope(tmp_path: Path, file: str) -> Scope:
    root = tmp_path / "project"
    write(root, FILES, None)
    project = load_project(root)
    source = project.parse(root / file).source
    assert source is not None
    return Scope.of(source, project)


def test_each_collect_returns_its_own_forms(tmp_path: Path) -> None:
    scope = _scope(tmp_path, "shop/order.py")

    [first] = forms.collect(scope).by_class.values()
    [second] = forms.collect(scope).by_class.values()

    first[0].code = "CHANGED"
    assert second[0].code == "OLD_DECORATOR"


def test_each_collect_returns_its_own_unmatched_forms(tmp_path: Path) -> None:
    scope = _scope(tmp_path, "shop/setup.py")

    [first] = forms.collect(scope).unmatched
    [second] = forms.collect(scope).unmatched

    first.source = scope.source
    assert second.source is None


def test_functions_of_one_name_keep_their_own_bindings(tmp_path: Path) -> None:
    scope = _scope(tmp_path, "shop/setup.py")
    functions = [
        node
        for node in ast.walk(scope.source.tree)
        if isinstance(node, ast.FunctionDef)
    ]

    bound = [scope.bindings("name", function.body[-1]) for function in functions]

    assert len(functions) == 2
    assert bound == [[function.body[0]] for function in functions]


def _choice(tmp_path: Path, path: Path) -> FileResult:
    root = tmp_path / "project"
    write(root, {"shop.py": path.read_text()}, None)
    [result] = scan(root)
    return result


@pytest.mark.parametrize("path", _choices("named"), ids=lambda path: path.stem)
def test_a_call_gives_the_base_to_the_class_that_it_names(
    tmp_path: Path, path: Path
) -> None:
    result = _choice(tmp_path, path)

    assert result.rewritten is not None
    assert re.search(r"class Order\(Aggregate\):.*\n +named = True", result.rewritten)
    assert not re.search(
        r"class Order\(Aggregate\):.*\n +named = False", result.rewritten
    )
    assert "domain.aggregate(" not in result.rewritten


@pytest.mark.parametrize("path", _choices("unsettled"), ids=lambda path: path.stem)
def test_a_call_stays_when_the_source_does_not_settle_its_class(
    tmp_path: Path, path: Path
) -> None:
    result = _choice(tmp_path, path)

    assert not result.changed
    [form] = result.left
    assert "does not settle which class this call names" in form.finding.remediation


def test_a_call_stays_after_a_registration_whose_arguments_bind_the_name(
    tmp_path: Path,
) -> None:
    earlier = TREES / "class_choice" / "unsettled" / "bound_in_arguments.py"
    path = tmp_path / "shop.py"
    path.write_text(earlier.read_text() + "domain.register(Order)\n")

    result = _choice(tmp_path, path)

    assert not result.changed
    [form] = result.left
    assert "does not settle which class this call names" in form.finding.remediation
