"""The text fields of a message in the dx pack have the limits of its aggregate.

A ``str`` or ``str | None`` field of an event or command can have the name of
such a field on its aggregate, or on an entity of that aggregate. The message
field then states the same ``max_length``, or none when the aggregate field has
none. A shorter limit makes the message raise ``ValidationError`` for a value
the aggregate holds. A longer or missing one accepts a value the aggregate
refuses. The rule compares the elements of one page, fragments included, or of
one asset folder.
"""

import ast
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import pytest

from protean import dx
from tests.support.snippets import extract_blocks

pytestmark = pytest.mark.no_test_domain

PACK_ROOT = Path(str(dx.pack_files()))

if not PACK_ROOT.is_dir():
    pytest.skip(
        "DX pack is not unpacked on disk; this test reads the pack by path",
        allow_module_level=True,
    )

NO_LIMIT = "none"


class _Text(NamedTuple):
    """A text field, with the aggregate or entity that owns it."""

    location: str
    element: str
    is_message: bool
    owner: str
    name: str
    limit: str


def _groups(root: Path) -> Iterator[list[tuple[str, int, str]]]:
    """Yield the ``(path, first line, source)`` entries of each page and asset."""
    assets: dict[Path, list[tuple[str, int, str]]] = {}
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root).as_posix()
        if path.suffix == ".md":
            blocks = extract_blocks(path.read_text(encoding="utf-8"))
            yield [(name, block.line, block.source) for block in blocks]
        elif path.suffix == ".py":
            folder = path.parent
            while folder.parent.name != "assets" and folder != root:
                folder = folder.parent
            assets.setdefault(folder, []).append(
                (name, 1, path.read_text(encoding="utf-8"))
            )
    yield from assets.values()


def _limit(value: ast.expr | None) -> str:
    if isinstance(value, ast.Call):
        for option in value.keywords:
            if option.arg == "max_length":
                return ast.unparse(option.value)
    return NO_LIMIT


def _text_fields(path: str, line: int, source: str) -> Iterator[_Text]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return
    for cls in (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)):
        bases = {ast.unparse(base) for base in cls.bases}
        if not bases & {"Aggregate", "Entity", "Event", "Command"}:
            continue
        owner = next(
            (
                ast.unparse(option.value).strip("'")
                for option in cls.keywords
                if option.arg == "part_of"
            ),
            cls.name,
        )
        for node in cls.body:
            if isinstance(node, ast.AnnAssign) and ast.unparse(node.annotation) in {
                "str",
                "str | None",
            }:
                yield _Text(
                    f"{path}:{line + node.lineno - 1}",
                    cls.name,
                    bool(bases & {"Event", "Command"}),
                    owner,
                    ast.unparse(node.target),
                    _limit(node.value),
                )


def limit_problems(root: Path) -> tuple[int, list[str]]:
    """Return the number of limits compared and the ones that differ.

    A pair of fields with no limit on either side is not counted.
    """
    compared = 0
    problems = []
    for group in _groups(root):
        fields = [text for entry in group for text in _text_fields(*entry)]
        for message in fields:
            if not message.is_message:
                continue
            limits = {
                text.limit
                for text in fields
                if not text.is_message
                and (text.owner, text.name) == (message.owner, message.name)
            }
            compared += bool(limits) and limits | {message.limit} != {NO_LIMIT}
            if limits - {message.limit}:
                problems.append(
                    f"{message.location}: {message.element}.{message.name} takes "
                    f"{message.limit}, {message.owner} takes {sorted(limits)}"
                )
    return compared, problems


def test_every_message_limit_matches_its_aggregate():
    compared, problems = limit_problems(PACK_ROOT)

    assert compared > 50
    assert problems == [], "\n".join(problems)


_PAGE = """# Order

```python
class LineItem(Entity, part_of="Order"):
    sku: str = field(max_length=30)

class Order(Aggregate):
    customer: str = field(max_length=50)
    note: str | None = None
```

```python
class OrderPlaced(Event, part_of="Order"):
    {declaration}
```
"""


def _write_order_page(root: Path, declaration: str) -> Path:
    (root / "page.md").write_text(
        _PAGE.format(declaration=declaration), encoding="utf-8"
    )
    return root


@pytest.mark.parametrize(
    ("name", "limit", "owner_limit"),
    [
        ("customer", "36", "50"),
        ("customer", "60", "50"),
        ("sku", "20", "30"),
        ("note", "100", NO_LIMIT),
    ],
)
def test_a_limit_that_differs_is_reported(tmp_path, name, limit, owner_limit):
    root = _write_order_page(tmp_path, f"{name}: str = field(max_length={limit})")

    assert limit_problems(root) == (
        1,
        [
            (
                f"page.md:14: OrderPlaced.{name} takes {limit}, "
                f"Order takes ['{owner_limit}']"
            )
        ],
    )


@pytest.mark.parametrize(
    ("declaration", "name", "owner_limit"),
    [
        ("customer: str", "customer", "50"),
        ("customer: str | None = None", "customer", "50"),
        ("sku: str = field(min_length=1)", "sku", "30"),
    ],
)
def test_a_missing_limit_is_reported_when_the_owner_has_one(
    tmp_path, declaration, name, owner_limit
):
    assert limit_problems(_write_order_page(tmp_path, declaration)) == (
        1,
        [
            (
                f"page.md:14: OrderPlaced.{name} takes {NO_LIMIT}, "
                f"Order takes ['{owner_limit}']"
            )
        ],
    )


@pytest.mark.parametrize(
    ("declaration", "compared"),
    [
        ("customer: str = field(max_length=50)", 1),
        ("sku: str = field(max_length=30)", 1),
        ("note: str", 0),
        ("note: str | None = None", 0),
        ("reason: str = field(max_length=10)", 0),
    ],
)
def test_an_equal_limit_or_no_limit_on_both_is_accepted(
    tmp_path, declaration, compared
):
    assert limit_problems(_write_order_page(tmp_path, declaration)) == (compared, [])


def test_the_files_of_one_asset_folder_are_compared(tmp_path):
    asset = tmp_path / "skills/event/assets/placed"
    (asset / "app").mkdir(parents=True)
    (asset / "domain.py").write_text(
        "class Order(Aggregate):\n    customer: str = field(max_length=50)\n",
        encoding="utf-8",
    )
    (asset / "app/events.py").write_text(
        "class OrderPlaced(Event, part_of=Order):\n"
        "    customer: str = field(max_length=36)\n",
        encoding="utf-8",
    )

    assert limit_problems(tmp_path) == (
        1,
        [
            (
                "skills/event/assets/placed/app/events.py:2: OrderPlaced.customer "
                "takes 36, Order takes ['50']"
            )
        ],
    )
