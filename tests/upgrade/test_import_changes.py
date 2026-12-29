"""The imports that a pass of ``protean upgrade`` adds."""

import runpy
from pathlib import Path

import pytest

from protean.upgrade_rewrite.imports import ImportChanges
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
