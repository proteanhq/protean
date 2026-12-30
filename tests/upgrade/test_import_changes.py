"""The imports that a pass of ``protean upgrade`` adds."""

import runpy
from pathlib import Path

import pytest

from protean.upgrade_rewrite.imports import ImportChanges, require_late_imports
from protean.upgrade_rewrite.scope import Scope, load_project
from protean.upgrade_rewrite.source import Edit
from tests.support.upgrade_roles import upgrade


def test_each_added_import_is_listed_by_the_name_it_binds():
    changes = ImportChanges()
    changes.require("shop.limits", "LIMIT")
    changes.require("shop.limits", "SIZE", "MAX_SIZE")
    changes.aliased["sqlalchemy"] = "sa"
    changes.plain.add("os.path")

    assert dict(changes.bindings()) == {
        "LIMIT": "shop.limits.LIMIT",
        "MAX_SIZE": "shop.limits.SIZE",
        "sa": "sqlalchemy",
        "os": "os",
    }


def _rewritten(tmp_path: Path, text: str) -> str:
    (tmp_path / "pyproject.toml").touch()
    path = tmp_path / "order.py"
    path.write_bytes(text.encode())
    upgrade(path)
    return path.read_bytes().decode()


def _run(tmp_path: Path) -> dict:
    """Run the rewritten module, which raises when a name has no value yet."""
    return runpy.run_path(str(tmp_path / "order.py"))


ORDER = """\
from protean import Aggregate
from protean.fields import {function}


class Order(Aggregate):
    {name} = {function}({arguments})


"""


class TestAnImportBelowTheFirstUse:
    """The module already imports from the same place, below the class that needs the name."""

    @pytest.mark.parametrize(
        "function, name, arguments, late, first",
        [
            pytest.param(
                *("List", "lines", "required=True"),
                "from typing import Annotated\n",
                "from typing import Any\n",
                id="another-name-of-the-module",
            ),
            pytest.param(
                *("List", "lines", "required=True"),
                "from typing import Any\n",
                "from typing import Any\n",
                id="the-same-name",
            ),
            pytest.param(
                *("Decimal", "total", "required=True"),
                "from decimal import Decimal as D\n",
                "from decimal import Decimal as D\n",
                id="an-alias",
            ),
            pytest.param(
                *("Date", "placed_on", "required=True"),
                "import datetime\n",
                "import datetime\n",
                id="a-plain-import",
            ),
            pytest.param(
                *("Date", "placed_on", "required=True"),
                "import datetime as dt\n",
                "import datetime as dt\n",
                id="a-plain-import-with-an-alias",
            ),
            pytest.param(
                *("Date", "placed_on", "required=True"),
                "import uuid\n",
                "import datetime\n",
                id="a-new-import-beside-a-late-one",
            ),
        ],
    )
    def test_the_name_is_imported_above_the_class(
        self, tmp_path, function, name, arguments, late, first
    ):
        old = ORDER.format(function=function, name=name, arguments=arguments) + late
        text = _rewritten(tmp_path, old)
        assert text.startswith(first), text
        assert text.endswith("\n\n" + late), text
        assert f"{function}(" not in text
        assert name in _run(tmp_path)["Order"].__annotations__

    def test_the_new_field_function(self, tmp_path):
        old = (
            ORDER.format(function="String", name="code", arguments="max_length=5")
            + "from protean.fields import field\n"
        )
        text = _rewritten(tmp_path, old)
        assert text.startswith(
            "from protean import Aggregate\nfrom protean.fields import field\n"
        )
        assert "code: str | None = field(max_length=5, default=None)" in text
        _run(tmp_path)

    def test_line_endings_stay(self, tmp_path):
        old = (
            ORDER.format(function="List", name="lines", arguments="required=True")
            + "from typing import Annotated\n"
        )
        text = _rewritten(tmp_path, old.replace("\n", "\r\n"))
        assert text.startswith("from typing import Any\r\n")
        assert "\n" not in text.replace("\r\n", "")
        _run(tmp_path)

    def test_a_docstring_and_a_future_import_stay_first(self, tmp_path):
        head = '"""Orders."""\n\nfrom __future__ import annotations\n\n'
        old = (
            head
            + ORDER.format(function="List", name="lines", arguments="required=True")
            + "from typing import Annotated\n"
        )
        text = _rewritten(tmp_path, old)
        assert text.startswith(head.rstrip("\n") + "\n")
        assert text.index("from typing import Any\n") < text.index("class Order")
        _run(tmp_path)

    def test_a_type_checking_import_does_not_count(self, tmp_path):
        old = (
            "from typing import TYPE_CHECKING\n\n"
            + ORDER.format(function="Date", name="placed_on", arguments="required=True")
            + "if TYPE_CHECKING:\n    from datetime import date\n"
        )
        text = _rewritten(tmp_path, old)
        assert text.startswith("import datetime\nfrom typing import TYPE_CHECKING\n")
        assert "placed_on: datetime.date\n" in text
        _run(tmp_path)


def test_an_import_between_two_classes_gains_the_name_that_only_the_second_reads(
    tmp_path,
):
    old = (
        ORDER.format(function="String", name="code", arguments="required=True")
        + "from typing import Annotated\n\nfrom protean.fields import List\n\n\n"
        + "class Cart(Aggregate):\n    lines = List(required=True)\n"
    )
    text = _rewritten(tmp_path, old)
    assert text.count("from typing import") == 1
    assert "from typing import Annotated, Any\n" in text
    _run(tmp_path)


def test_an_early_import_gains_the_name(tmp_path):
    old = "from typing import Annotated\n\n" + ORDER.format(
        function="List", name="lines", arguments="required=True"
    )
    text = _rewritten(tmp_path, old)
    assert text.startswith("from typing import Annotated, Any\n\nfrom protean import")
    assert text.count("from typing import") == 1
    _run(tmp_path)


def test_an_early_alias_is_used_as_it_is(tmp_path):
    old = "from decimal import Decimal as D\n\n" + ORDER.format(
        function="Decimal", name="total", arguments="required=True"
    )
    text = _rewritten(tmp_path, old)
    assert text.count("import Decimal as D") == 1
    assert "total: D = field(" in text or "total: D\n" in text
    _run(tmp_path)


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(
            'String(max_length=5, description="the field code")', id="a-string"
        ),
        pytest.param(
            "String(\n        max_length=5,  # the field code\n    )", id="a-comment"
        ),
    ],
)
def test_a_word_of_the_old_text_is_no_use_of_the_name(tmp_path, call):
    old = (
        "from protean import Aggregate\nfrom protean.fields import String\n\n\n"
        f"class Order(Aggregate):\n    code = {call}\n\n\n"
        "from protean.fields import field\n"
    )
    text = _rewritten(tmp_path, old)
    assert text.startswith(
        "from protean import Aggregate\nfrom protean.fields import field\n"
    )
    assert "code: str | None = field(max_length=5" in text
    _run(tmp_path)


def test_a_class_in_a_function_that_the_module_calls(tmp_path):
    old = (
        "from protean import Aggregate\nfrom protean.fields import Date\n\n\n"
        "def build():\n"
        "    class Order(Aggregate):\n"
        "        placed_on = Date(required=True)\n\n"
        "    return Order\n\n\n"
        "Order = build()\n\n"
        "import datetime\n"
    )
    text = _rewritten(tmp_path, old)
    assert text.startswith("import datetime\n")
    assert "        placed_on: datetime.date\n" in text
    assert "placed_on" in _run(tmp_path)["Order"].__annotations__


def test_an_import_between_two_classes_that_both_read_the_name(tmp_path):
    old = (
        ORDER.format(function="List", name="lines", arguments="required=True")
        + "from typing import Any\n\n\n"
        + "class Cart(Aggregate):\n    lines = List(required=True)\n"
    )
    text = _rewritten(tmp_path, old)
    assert text.startswith("from typing import Any\n")
    assert text.count("lines: list[Any]") == 2
    _run(tmp_path)


def test_a_base_class_that_only_a_type_checker_imports(tmp_path):
    old = (
        "from typing import TYPE_CHECKING\n\n"
        "from protean import Domain\n"
        "from protean.fields import String\n\n"
        "if TYPE_CHECKING:\n    from protean import Aggregate\n\n"
        "domain = Domain()\n\n\n"
        "@domain.aggregate\nclass Order:\n    code = String(max_length=5)\n"
    )
    text = _rewritten(tmp_path, old)
    assert "\nfrom protean import Aggregate, Domain\n" in text
    assert "class Order(Aggregate):" in text
    _run(tmp_path)


DATE = {"datetime": [("date", None)]}


@pytest.mark.parametrize(
    "text, new, added",
    [
        pytest.param(
            "code = 1\nfrom datetime import date\n", "date()", DATE, id="a-late-import"
        ),
        pytest.param(
            "code = lambda: date()\nfrom datetime import date\n",
            "date()",
            DATE,
            id="the-old-code-reads-the-name-in-a-lambda",
        ),
        pytest.param(
            "code = date\nfrom datetime import date\n",
            "date()",
            {},
            id="the-old-code-reads-the-name",
        ),
        pytest.param(
            "code = 1\nfrom datetime import date\n",
            'order.date("date")  # date',
            {},
            id="an-attribute-a-string-and-a-comment",
        ),
        pytest.param(
            "code = 1\nfrom datetime import date\nfrom calendar import date\n",
            "date()",
            {},
            id="two-paths",
        ),
        pytest.param(
            "code = 1\ntry:\n    from datetime import date\nfinally:\n    pass\n",
            "date()",
            {},
            id="an-import-in-a-block",
        ),
        pytest.param(
            "code = 1\nif DEBUG:\n    from datetime import date\n",
            "date()",
            {},
            id="an-import-under-another-condition",
        ),
        pytest.param(
            "code = 1\nif TYPE_CHECKING:\n    from datetime import date\n",
            "date()",
            DATE,
            id="an-import-for-type-checkers",
        ),
        pytest.param(
            "code = 1\nif TYPE_CHECKING:\n    pass\nelse:\n    from datetime import date\n",
            "date()",
            {},
            id="an-import-that-type-checkers-skip",
        ),
        pytest.param(
            "code = 1\nfrom shop import date\n", "date()", {}, id="a-project-module"
        ),
        pytest.param("code = 1\ndate = int\n", "date()", {}, id="no-import"),
    ],
)
def test_the_late_imports_that_an_edit_needs(tmp_path, text, new, added):
    (tmp_path / "pyproject.toml").touch()
    path = tmp_path / "order.py"
    path.write_text(text)
    project = load_project(path)
    source = project.parse(path).source
    changes = ImportChanges()
    edit = Edit(0, text.index("\n"), f"code = {new}")
    require_late_imports(source, Scope.of(source, project), [edit], changes)
    assert changes.add == added
