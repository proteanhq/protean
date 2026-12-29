"""Check the money field rule and the aggregate link rule in the dx pack.

1. A money field annotated with ``float``, ``int`` or ``Decimal`` is a
   ``Decimal`` declared with ``field(precision=19, scale=4)``. The rule covers
   every block of the pack, fragments included. A "wrong" example about another
   topic still declares money the right way. A count such as a stock level takes
   a name outside the money pattern.
2. In the skills that teach field declarations, no field in runnable code is
   annotated with an aggregate that the same source declares. A link to another
   aggregate is a field that holds its id. Runnable code is an asset or a block
   that is not a fragment. The scan skips fragments, because the "wrong"
   examples that annotate a field with an aggregate are fragments.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from protean import dx
from tests.support.snippets import extract_blocks

pytestmark = pytest.mark.no_test_domain

PACK_ROOT = Path(str(dx.pack_files()))
SKILLS_ROOT = PACK_ROOT / dx.SKILLS_DIR
SKILLS = (
    "aggregate",
    "entity",
    "value-object",
    "add-field",
    "refactor-extract-value-object",
)

if not SKILLS_ROOT.is_dir():
    pytest.skip(
        "DX pack is not unpacked on disk; this test reads skills by path",
        allow_module_level=True,
    )

_MONEY_NAME = re.compile(
    r"(^|_)(price|amount|total|balance|subtotal|cost|fee|limit|deposit|tax)s?($|_)"
)
_NUMBER_TYPES = {"float", "int", "Decimal", "decimal.Decimal"}


def _subfolders(root: Path) -> tuple[str, ...]:
    return tuple(sorted(path.name for path in root.iterdir() if path.is_dir()))


def _sources(root: Path, skills: tuple[str, ...]) -> Iterator[tuple[str, str, bool]]:
    """Yield ``(location, source, is_fragment)`` for every block and asset."""
    for skill in skills:
        for path in sorted((root / skill).rglob("*")):
            if path.suffix == ".md":
                for block in extract_blocks(path.read_text(encoding="utf-8")):
                    yield f"{path}:{block.line}", block.source, block.fragment
            elif path.suffix == ".py":
                yield f"{path}:1", path.read_text(encoding="utf-8"), False


def _parse(source: str) -> ast.Module | None:
    try:
        return ast.parse(source)
    except SyntaxError:
        return None


def _declared_fields(tree: ast.Module) -> Iterator[tuple[ast.ClassDef, ast.AnnAssign]]:
    """Yield ``(class, statement)`` for each annotated name in a class body.

    A Pydantic model declares no domain fields, so its body is left out.
    """
    for cls in (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)):
        if any(ast.unparse(base) == "BaseModel" for base in cls.bases):
            continue
        for node in cls.body:
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                yield cls, node


def _annotated_names(tree: ast.Module) -> Iterator[ast.AnnAssign]:
    """Yield each annotated name in a class body or at the top level of a block."""
    yield from (node for _, node in _declared_fields(tree))
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            yield node


def _unquoted(annotation: ast.expr) -> ast.expr:
    """Return the expression that a quoted annotation holds."""
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        return ast.parse(annotation.value, mode="eval").body
    return annotation


def _without_none(annotation: ast.expr) -> str:
    """Return the annotation's text without ``| None`` or ``Optional[...]``."""
    node = _unquoted(annotation)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        sides = [_without_none(node.left), _without_none(node.right)]
        return " | ".join(side for side in sides if side != "None")
    if isinstance(node, ast.Subscript) and ast.unparse(node.value) in {
        "Optional",
        "typing.Optional",
    }:
        return _without_none(node.slice)
    return ast.unparse(node)


def _is_decimal_19_4(node: ast.AnnAssign) -> bool:
    if _without_none(node.annotation) not in {"Decimal", "decimal.Decimal"}:
        return False
    if not isinstance(node.value, ast.Call) or ast.unparse(node.value.func) != "field":
        return False
    options = {k.arg: ast.unparse(k.value) for k in node.value.keywords}
    return options.get("precision") == "19" and options.get("scale") == "4"


def money_problems(root: Path) -> tuple[int, list[str]]:
    """Return the number of money fields seen and the ones not ``Decimal`` at (19, 4)."""
    seen = 0
    problems = []
    for location, source, _ in _sources(root, _subfolders(root)):
        tree = _parse(source)
        if tree is None:
            continue
        for node in _annotated_names(tree):
            if (
                not _MONEY_NAME.search(ast.unparse(node.target))
                or _without_none(node.annotation) not in _NUMBER_TYPES
            ):
                continue
            seen += 1
            if not _is_decimal_19_4(node):
                problems.append(f"{location} (+{node.lineno - 1}): {ast.unparse(node)}")
    return seen, problems


def _named_types(annotation: ast.expr) -> set[str]:
    """Return every name an annotation uses as a type, inside a quoted part too.

    The values of a ``Literal`` and the metadata of an ``Annotated`` name no type.
    """
    if isinstance(annotation, ast.Name):
        return {annotation.id}
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        return _named_types(_unquoted(annotation))
    parts = list(ast.iter_child_nodes(annotation))
    if isinstance(annotation, ast.Subscript):
        generic = ast.unparse(annotation.value).rpartition(".")[2]
        if generic == "Literal":
            return set()
        if generic == "Annotated" and isinstance(annotation.slice, ast.Tuple):
            parts = [annotation.slice.elts[0]]
    return {
        name
        for part in parts
        if isinstance(part, ast.expr)
        for name in _named_types(part)
    }


def _aggregates(tree: ast.Module) -> set[str]:
    """Return the name of each class that subclasses ``Aggregate`` directly."""
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
        and any(
            ast.unparse(base).rpartition(".")[2] == "Aggregate" for base in node.bases
        )
    }


def link_problems(root: Path) -> tuple[int, list[str]]:
    """Return the number of runnable annotations read and those that name an aggregate."""
    seen = 0
    problems = []
    for location, source, fragment in _sources(root, SKILLS):
        tree = _parse(source)
        if fragment or tree is None:
            continue
        aggregates = _aggregates(tree)
        for cls, node in _declared_fields(tree):
            seen += 1
            problems.extend(
                f"{location} (+{node.lineno - 1}): {cls.name}."
                f"{ast.unparse(node.target)} names the aggregate {name}"
                for name in sorted(_named_types(node.annotation) & aggregates)
            )
    return seen, problems


def test_every_money_field_is_a_decimal_with_precision_19_and_scale_4():
    seen, problems = money_problems(PACK_ROOT)
    assert seen > 300, (
        f"only {seen} money fields found; the scan is not reading the skills"
    )
    assert problems == []


def test_no_runnable_field_is_annotated_with_an_aggregate():
    seen, problems = link_problems(SKILLS_ROOT)
    assert seen > 0, "no annotations found; the scan is not reading the skills"
    assert problems == []


def _skill_page(tmp_path: Path, body: str, skill: str = "aggregate") -> Path:
    page = tmp_path / skill / "SKILL.md"
    page.parent.mkdir(parents=True)
    page.write_text(f"```python\n{body}\n```\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(
    "declaration",
    [
        "price: float = field()",
        "price: float | None = None",
        "price: Optional[float] = None",
        "price: 'float | None' = None",
        "price: int",
        "price: Decimal",
        "total_amount: Decimal = field()",
        "total_amount: Decimal = field(precision=19)",
        "total_amount: decimal.Decimal = field(precision=10, scale=4)",
        "total_amount: float = field(precision=19, scale=4)",
    ],
)
def test_a_money_field_of_another_shape_is_reported(tmp_path, declaration):
    root = _skill_page(tmp_path, f"class Order(Aggregate):\n    {declaration}")
    assert money_problems(root) == (
        1,
        [f"{root}/aggregate/SKILL.md:2 (+1): {declaration}"],
    )


@pytest.mark.parametrize(
    "declaration",
    [
        "price: Decimal = field(precision=19, scale=4)",
        "price: decimal.Decimal = field(precision=19, scale=4)",
        "price: Decimal | None = field(precision=19, scale=4, default=None)",
        "price: None | Decimal = field(precision=19, scale=4, default=None)",
        "price: Optional[Decimal] = field(precision=19, scale=4, default=None)",
    ],
)
def test_a_decimal_with_precision_19_and_scale_4_is_accepted(tmp_path, declaration):
    root = _skill_page(tmp_path, f"class Order(Aggregate):\n    {declaration}")
    assert money_problems(root) == (1, [])


def test_a_float_deposit_in_any_skill_is_reported(tmp_path):
    root = _skill_page(
        tmp_path,
        "class OpenAccount(Command):\n    initial_deposit: float",
        skill="command",
    )
    assert money_problems(root) == (
        1,
        [f"{root}/command/SKILL.md:2 (+1): initial_deposit: float"],
    )


def test_a_float_price_outside_a_class_is_reported(tmp_path):
    root = _skill_page(tmp_path, "price: float = field()")
    assert money_problems(root) == (
        1,
        [f"{root}/aggregate/SKILL.md:2 (+0): price: float = field()"],
    )


def test_a_float_price_in_a_fragment_is_reported(tmp_path):
    root = _skill_page(
        tmp_path, "# fragment\nclass Order(Aggregate):\n    price: float"
    )
    assert money_problems(root) == (
        1,
        [f"{root}/aggregate/SKILL.md:2 (+2): price: float"],
    )


@pytest.mark.parametrize(
    "source",
    [
        "class Place(Aggregate):\n    latitude: float = field()",
        "class Order(Aggregate):\n    total: Money",
        "class PlaceOrderRequest(BaseModel):\n    total: float",
    ],
)
def test_a_field_that_holds_no_money_number_is_not_counted(tmp_path, source):
    assert money_problems(_skill_page(tmp_path, source)) == (0, [])


_CUSTOMER = "class Customer(Aggregate):\n    name: str\n\n"


@pytest.mark.parametrize(
    "annotation",
    [
        "Customer",
        "Customer | None",
        "list[Customer]",
        "'Customer'",
        "list['Customer']",
        "'Customer | None'",
        "Annotated[Customer, 'the buyer']",
    ],
)
def test_an_annotation_that_names_an_aggregate_is_reported(tmp_path, annotation):
    root = _skill_page(
        tmp_path, f"{_CUSTOMER}class Order(Aggregate):\n    customer: {annotation}"
    )
    location = f"{root}/aggregate/SKILL.md:2 (+4)"
    assert link_problems(root) == (
        2,
        [f"{location}: Order.customer names the aggregate Customer"],
    )


@pytest.mark.parametrize(
    "source",
    [
        "class Order(Aggregate):\n    customer_id: CustomerId",
        "class Item(Entity):\n    name: str\nclass Order(Aggregate):\n    item: Item",
    ],
)
def test_an_identity_type_or_a_child_entity_is_accepted(tmp_path, source):
    seen, problems = link_problems(_skill_page(tmp_path, _CUSTOMER + source))
    assert seen >= 2
    assert problems == []


@pytest.mark.parametrize(
    "annotation",
    [
        "Literal['in progress']",
        "Literal['Customer']",
        "typing.Literal['Customer'] | None",
        "Annotated[str, 'Customer']",
        "Annotated[str, 'the buyer']",
    ],
)
def test_a_literal_value_and_annotated_metadata_name_no_aggregate(tmp_path, annotation):
    root = _skill_page(
        tmp_path, f"{_CUSTOMER}class Order(Aggregate):\n    status: {annotation}"
    )
    assert link_problems(root) == (2, [])


def test_a_fragment_that_names_an_aggregate_is_skipped(tmp_path):
    root = _skill_page(
        tmp_path,
        f"# fragment\n{_CUSTOMER}class Order(Aggregate):\n    customer: Customer",
    )
    assert link_problems(root) == (0, [])
