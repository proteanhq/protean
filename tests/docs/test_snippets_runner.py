# tests/docs/test_doc_pages_run.py runs the real documentation pages through
# tests/support/snippets.py. These tests run small pages under tmp_path through
# the same code.

from __future__ import annotations

import re
import shutil
import signal
import subprocess
import time
from collections.abc import Sequence
from pathlib import Path

import pytest

from tests.support.snippets import (
    FILE_TIMEOUT,
    Block,
    SnippetError,
    builds_domain,
    evaluate_one,
    extract_blocks,
    extract_toml_blocks,
    include_expander,
    parse_problems,
    read_domains,
    read_include,
    run_snippets,
)

pytestmark = pytest.mark.no_test_domain

SNIPPET_CHECKS = Path(__file__).parent / "snippet_checks"


@pytest.fixture
def bases(tmp_path: Path) -> tuple[Path, Path]:
    first = tmp_path / "docs_src"
    second = tmp_path / "examples"
    first.mkdir()
    second.mkdir()
    shutil.copy(SNIPPET_CHECKS / "shop.py", first)
    (second / "extra.py").write_text("EXTRA = 1\n", encoding="utf-8")
    return first, second


def _write(tmp_path: Path, text: str, name: str = "page.md") -> Path:
    root = tmp_path / "docs"
    page = root / name
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(text, encoding="utf-8")
    return page


def _run(
    tmp_path: Path,
    pages: list[Path],
    bases: tuple[Path, Path],
    timeout: float = 30.0,
    shutdown_timeout: float | None = None,
    pythonpath: Sequence[Path] = (),
) -> list[dict]:
    return run_snippets(
        tmp_path / "docs",
        pages,
        tmp_path,
        timeout=timeout,
        expand=include_expander(bases),
        shutdown_timeout=shutdown_timeout,
        pythonpath=pythonpath,
    )


def test_py_and_attributed_fences_are_found_and_other_languages_are_not():
    text = (
        "```py\na = 1\n```\n"
        '```python hl_lines="2" title="x.py"\nb = 2\n```\n'
        "~~~python\nc = 3\n~~~\n"
        "````python\nd = '```'\n````\n"
        "```pycon\n>>> e = 5\n```\n"
        "```ipython\nIn [1]: f = 6\n```\n"
        "```bash\ng=7\n```\n"
    )
    assert [b.source for b in extract_blocks(text)] == [
        "a = 1\n",
        "b = 2\n",
        "c = 3\n",
        "d = '```'\n",
    ]


def test_a_tilde_fence_is_closed_only_by_tildes():
    text = "~~~python\na = 1\n```\nb = 2\n~~~\n"
    assert [b.source for b in extract_blocks(text)] == ["a = 1\n```\nb = 2\n"]


def test_a_python_fence_inside_a_longer_fence_is_not_a_block():
    text = (
        "````markdown\n"
        "```python\n"
        'raise ValueError("shown")\n'
        "```\n"
        "````\n"
        "\n"
        "```python\n"
        "x = 1\n"
        "```\n"
    )
    assert extract_blocks(text) == [Block(line=8, source="x = 1\n", fragment=False)]


def test_a_python_opener_inside_a_text_fence_is_content():
    text = "```text\n```python\nraise ValueError\n```\nraise ValueError\n"
    # The ``python`` line is content, and the next bare fence closes ``text``.
    assert extract_blocks(text) == []


def test_a_toml_fence_inside_a_tilde_fence_is_not_a_block():
    text = '~~~text\n```toml\nshown = "yes"\n```\n~~~\n```toml\nreal = "yes"\n```\n'
    assert extract_toml_blocks(text) == [
        Block(line=7, source='real = "yes"\n', fragment=False)
    ]


def test_a_python_opener_inside_a_bare_fence_is_content():
    text = "```\n```python\nraise ValueError\n```\nraise ValueError\n"
    assert extract_blocks(text) == []


def test_a_shorter_fence_does_not_close_a_longer_skipped_fence():
    text = "````text\n```\n```python\nraise ValueError\n```\n````\n"
    assert extract_blocks(text) == []


def test_a_tilde_line_does_not_close_a_backtick_skipped_fence():
    text = "```text\n~~~\n```python\nraise ValueError\n```\n```python\nx = 1\n```\n"
    assert extract_blocks(text) == [Block(line=7, source="x = 1\n", fragment=False)]


def test_a_backtick_line_with_a_backtick_in_its_info_is_not_a_fence():
    text = "``` a ` b\n```python\nx = 1\n```\n"
    assert extract_blocks(text) == [Block(line=3, source="x = 1\n", fragment=False)]


def test_a_backtick_in_a_quoted_option_does_not_stop_a_fence():
    text = '```text title="`x`"\n```python\nraise ValueError\n```\n'
    # ``pymdownx.superfences`` renders the ``python`` line as content.
    assert extract_blocks(text) == []


def test_a_python_fence_with_a_backtick_in_its_title_is_a_block():
    text = '```python title="a`b"\nx = 1\n```\n'
    assert extract_blocks(text) == [Block(line=2, source="x = 1\n", fragment=False)]


def test_a_backtick_in_a_brace_attribute_does_not_stop_a_fence():
    text = '```toml{ title="`x`" }\nreal = "yes"\n```\n'
    assert extract_toml_blocks(text) == [
        Block(line=2, source='real = "yes"\n', fragment=False)
    ]


def test_a_quoted_brace_in_a_brace_attribute_does_not_end_the_attribute():
    text = '```python {title="}a`b"}\nx = 1\n```\n'
    assert extract_blocks(text) == [Block(line=2, source="x = 1\n", fragment=False)]


def test_a_python_fence_inside_a_fence_with_a_quoted_brace_is_content():
    text = '```text {title="}a`b"}\n```python\nraise ValueError\n```\n'
    assert extract_blocks(text) == []


def test_blocks_under_a_tab_and_an_admonition_are_dedented():
    text = (
        '=== "Tab"\n'
        "\n"
        "    ```python\n"
        "    class A:\n"
        "        x = 1\n"
        "    ```\n"
        "\n"
        "!!! note\n"
        "    ```python\n"
        "        # fragment\n"
        "        def f(self):\n"
        "    ```\n"
    )
    assert extract_blocks(text) == [
        Block(line=4, source="class A:\n    x = 1\n", fragment=False),
        Block(line=10, source="# fragment\ndef f(self):\n", fragment=True),
    ]


def test_a_named_section_includes_its_lines_without_markers(bases):
    assert read_include("shop.py:model", bases) == (
        "class Order(Aggregate):\n    name: str | None = None"
    )


def test_a_whole_file_include_drops_the_section_markers(bases):
    assert read_include("shop.py", bases) == (
        "from protean import Aggregate\n\n\n"
        "class Order(Aggregate):\n    name: str | None = None\n\n\nVALUE = 2"
    )


def test_a_line_range_counts_from_one_and_drops_the_section_markers(bases):
    # Lines 6 to 11 hold the field, the end marker, two blank lines, the
    # start marker and VALUE.
    assert (
        read_include("shop.py:6:11", bases)
        == "    name: str | None = None\n\n\nVALUE = 2"
    )


def test_a_line_range_past_the_end_stops_at_the_last_line(bases):
    assert read_include("shop.py:11:40", bases) == "VALUE = 2"


def test_the_second_base_path_is_searched(bases):
    assert read_include("extra.py", bases) == "EXTRA = 1"


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        ("shop.py:1:2:3", "unknown include form 'shop.py:1:2:3'"),
        ("shop.py:", "unknown include form 'shop.py:'"),
        (":model", "unknown include form ':model'"),
        ("gone.py", "no file 'gone.py' under docs_src, examples"),
        (
            "shop.py:missing",
            "include 'shop.py:missing': no section 'missing' in shop.py",
        ),
        (
            "shop.py:20:30",
            "include 'shop.py:20:30' asks for lines 20 to 30, but shop.py has 12 lines",
        ),
        (
            "shop.py:0:2",
            "include 'shop.py:0:2' asks for lines 0 to 2, but shop.py has 12 lines",
        ),
        ("../outside.py", "no file '../outside.py' under docs_src, examples"),
    ],
)
def test_a_broken_include_raises_a_message_naming_it(bases, spec, message):
    with pytest.raises(SnippetError) as error:
        read_include(spec, bases)
    assert str(error.value) == message


def test_an_included_line_has_the_page_line_of_its_include(bases):
    block = Block(
        line=10,
        source='before = 1\n--8<-- "shop.py:model"\nafter = 2\n',
        fragment=False,
    )

    expanded = include_expander(bases)(block)

    assert expanded.source.splitlines()[0] == "before = 1"
    assert [
        expanded.page_line(number)
        for number, _ in enumerate(expanded.source.splitlines(), start=1)
    ] == [10, 11, 11, 12]


def test_a_block_with_no_include_counts_its_lines_from_the_page_line():
    block = Block(line=10, source="first = 1\nsecond = 2\n", fragment=False)

    assert [block.page_line(1), block.page_line(2)] == [10, 11]


def test_an_absolute_include_path_is_refused(tmp_path, bases):
    outside = tmp_path / "outside.py"
    outside.write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(SnippetError) as error:
        read_include(str(outside), bases)
    assert str(error.value) == f"no file {str(outside)!r} under docs_src, examples"


def test_a_relative_include_that_leaves_the_base_is_refused(tmp_path, bases):
    (tmp_path / "outside.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(SnippetError):
        read_include("../outside.py", bases)


def test_a_section_ends_at_its_first_end_marker(bases):
    (bases[0] / "twice.py").write_text(
        "# --8<-- [start:a]\nx = 1\n# --8<-- [end:a]\ny = 2\n# --8<-- [end:a]\n",
        encoding="utf-8",
    )
    assert read_include("twice.py:a", bases) == "x = 1"


def test_a_section_without_an_end_marker_raises(bases):
    (bases[0] / "open.py").write_text("# --8<-- [start:a]\nx = 1\n", encoding="utf-8")
    with pytest.raises(SnippetError) as error:
        read_include("open.py:a", bases)
    assert str(error.value) == "include 'open.py:a': section 'a' has no end marker"


def test_included_lines_take_the_include_lines_indent(bases):
    expand = include_expander(bases)
    block = Block(
        line=3,
        source='class Box:\n    --8<-- "extra.py"\n    size = 2\n',
        fragment=False,
    )
    assert expand(block) == Block(
        line=3, source="class Box:\n    EXTRA = 1\n    size = 2\n", fragment=False
    )


def test_an_indented_section_inside_a_class_keeps_both_indents(bases):
    shutil.copy(SNIPPET_CHECKS / "methods.py", bases[0])
    expand = include_expander(bases)
    block = Block(
        line=3, source='class Box:\n    --8<-- "methods.py:m"\n', fragment=False
    )
    assert expand(block).source == (
        "class Box:\n        def size(self):\n            return 1\n"
    )


def test_a_block_of_only_an_indented_section_is_not_dedented(tmp_path, bases):
    shutil.copy(SNIPPET_CHECKS / "methods.py", bases[0])
    expand = include_expander(bases)
    block = Block(line=2, source='--8<-- "methods.py:m"\n', fragment=False)
    assert expand(block).source == "    def size(self):\n        return 1\n"
    page = _write(tmp_path, '```python\n--8<-- "methods.py:m"\n```\n')
    assert parse_problems(page, "page.md", expand) == [
        "page.md: line 2: SyntaxError on line 1 of the block: unexpected indent"
    ]


@pytest.mark.parametrize(
    "line",
    [
        "--8<-- 'extra.py'",
        '-8<- "extra.py"',
        ';--8<-- "extra.py"',
        "--8<--",
        '    ---8<--- "extra.py"',
    ],
)
def test_an_include_line_in_another_form_raises(bases, line):
    expand = include_expander(bases)
    with pytest.raises(SnippetError) as error:
        expand(Block(line=2, source=f"x = 1\n{line}\n", fragment=False))
    assert str(error.value) == f"unknown include form {line.strip()!r}"


def test_an_include_line_in_another_form_is_a_parse_problem(tmp_path, bases):
    page = _write(tmp_path, "```python\nx = 1\n--8<-- 'extra.py'\n```\n")
    assert parse_problems(page, "page.md", include_expander(bases)) == [
        "page.md: line 2: unknown include form \"--8<-- 'extra.py'\""
    ]


def test_the_fragment_marker_comes_from_the_page_not_the_include(bases):
    (bases[0] / "marked.py").write_text("# fragment\nx = 1\n", encoding="utf-8")
    expand = include_expander(bases)
    included = expand(Block(line=2, source='--8<-- "marked.py"\n', fragment=False))
    assert included.fragment is False
    marked = expand(
        Block(line=2, source='# fragment\n--8<-- "extra.py"\n', fragment=True)
    )
    assert marked == Block(line=2, source="# fragment\nEXTRA = 1\n", fragment=True)


def test_a_repl_transcript_in_a_python_fence_is_a_problem(tmp_path, bases):
    page = _write(tmp_path, "Text.\n```python\n>>> x = 1\n```\n")
    assert parse_problems(page, "page.md", include_expander(bases)) == [
        "page.md: line 3: a '>>>' transcript; fence it as 'pycon', not 'python'"
    ]
    page.write_text("Text.\n```pycon\n>>> x = 1\n```\n", encoding="utf-8")
    assert parse_problems(page, "page.md", include_expander(bases)) == []


def test_a_block_that_does_not_parse_is_a_problem_unless_a_fragment(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\nx = 1\n```\n"
        "```python\ndef f(self, ...): ...\n```\n"
        "```python\n# fragment\ndef g(self, ...): ...\n```\n",
    )
    assert parse_problems(page, "page.md", include_expander(bases)) == [
        "page.md: line 5: SyntaxError on line 1 of the block: invalid syntax"
    ]


def test_a_broken_include_is_a_parse_problem_naming_the_page(tmp_path, bases):
    page = _write(tmp_path, 'Text.\n```python\n--8<-- "shop.py:nope"\n```\n')
    assert parse_problems(page, "page.md", include_expander(bases)) == [
        "page.md: line 3: include 'shop.py:nope': no section 'nope' in shop.py"
    ]


def test_a_page_runs_includes_and_inline_blocks_in_one_namespace(tmp_path, bases):
    page = _write(
        tmp_path,
        "# Page\n"
        '--8<-- "gone.py"\n'
        "```python\n"
        '--8<-- "shop.py:model"\n'
        "```\n"
        "```python\n"
        "class OrderPlaced(Event, part_of=Order):\n"
        "    name: str | None = None\n"
        "```\n"
        "```python\n"
        "assert OrderPlaced.meta_.part_of is Order\n"
        "```\n",
    )
    # The include line outside a fence names a missing file and is ignored.
    assert _run(tmp_path, [page], bases) == [
        {"file": "page.md", "failure": None, "not_run": []}
    ]


def test_a_raising_block_names_the_page_line_and_blocks_not_run(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\nx = 1\n```\n"
        "```python\nraise ValueError('boom')\n```\n"
        "```python\ny = 2\n```\n",
    )
    (result,) = _run(tmp_path, [page], bases)
    assert evaluate_one(result, frozenset()) == [
        "page.md: line 5: ValueError: boom; not run: blocks at lines 8"
    ]


def test_a_broken_include_fails_the_page_and_runs_nothing(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\nraise ValueError('never run')\n```\n"
        '```python\n--8<-- "shop.py:1:2:3"\n```\n',
    )
    (result,) = _run(tmp_path, [page], bases)
    assert result == {
        "file": "page.md",
        "failure": "line 5: unknown include form 'shop.py:1:2:3'",
        "not_run": [2, 5],
    }


def _write_package(tmp_path: Path) -> Path:
    folder = tmp_path / "importable"
    (folder / "shelf").mkdir(parents=True)
    (folder / "shelf" / "__init__.py").write_text("TITLE = 'Dune'\n")
    return folder


def test_a_block_imports_a_package_from_a_pythonpath_folder(tmp_path, bases):
    folder = _write_package(tmp_path)
    page = _write(
        tmp_path, "```python\nfrom shelf import TITLE\nassert TITLE == 'Dune'\n```\n"
    )

    results = run_snippets(
        tmp_path / "docs",
        [page],
        tmp_path,
        expand=include_expander(bases),
        pythonpath=[folder],
    )

    assert results == [{"file": "page.md", "failure": None, "not_run": []}]


def test_without_the_pythonpath_folder_the_import_fails(tmp_path, bases):
    _write_package(tmp_path)
    page = _write(tmp_path, "```python\nfrom shelf import TITLE\n```\n")

    (result,) = _run(tmp_path, [page], bases)

    assert result["failure"] == ("line 2: ModuleNotFoundError: No module named 'shelf'")


def test_a_pythonpath_folder_comes_before_the_standard_library(tmp_path, bases):
    folder = tmp_path / "pkgs"
    folder.mkdir()
    (folder / "tabnanny.py").write_text("TITLE = 'Dune'\n", encoding="utf-8")
    page = _write(
        tmp_path, "```python\nimport tabnanny\nassert tabnanny.TITLE == 'Dune'\n```\n"
    )

    results = run_snippets(
        tmp_path / "docs",
        [page],
        tmp_path,
        expand=include_expander(bases),
        pythonpath=[folder],
    )

    assert results == [{"file": "page.md", "failure": None, "not_run": []}]


def test_a_relative_pythonpath_folder_resolves_against_the_caller(
    tmp_path, bases, monkeypatch
):
    _write_package(tmp_path)
    page = _write(
        tmp_path, "```python\nfrom shelf import TITLE\nassert TITLE == 'Dune'\n```\n"
    )
    monkeypatch.chdir(tmp_path)

    results = run_snippets(
        tmp_path / "docs",
        [page],
        tmp_path,
        expand=include_expander(bases),
        pythonpath=[Path("importable")],
    )

    assert results == [{"file": "page.md", "failure": None, "not_run": []}]


def test_a_fragment_is_skipped_and_the_blocks_after_it_run(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n# fragment\nmarker = 1\nraise ValueError('never run')\n```\n"
        "```python\nassert 'marker' not in globals()\nseen = True\n```\n"
        "```python\nassert seen\n```\n",
    )
    assert _run(tmp_path, [page], bases)[0]["failure"] is None


def test_blocks_under_a_tab_and_an_admonition_run(tmp_path, bases):
    page = _write(
        tmp_path,
        '=== "Tab"\n\n    ```python\n    total = 2\n    ```\n\n'
        "!!! note\n    ```python\n    assert total == 2\n    ```\n",
    )
    assert _run(tmp_path, [page], bases)[0]["failure"] is None


def test_a_page_that_binds_its_own_domain_has_it_initialized(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n"
        "domain = Domain(name='Mine')\n"
        "class Happened(Event, part_of='Missing'):\n"
        "    x: str | None = None\n"
        "```\n",
    )
    failure = _run(tmp_path, [page], bases)[0]["failure"]
    assert failure.startswith("init: ConfigurationError: ")
    assert "`Happened` references `Missing` via part_of" in failure


_STRICT_DOMAIN = (SNIPPET_CHECKS / "strict_domain.py").read_text(encoding="utf-8")


def test_a_domain_with_no_elements_is_initialized(tmp_path, bases):
    page = _write(tmp_path, "```python\n" + _STRICT_DOMAIN + "```\n")
    assert _run(tmp_path, [page], bases)[0]["failure"] == (
        "init: RuntimeError: init ran"
    )


def test_a_domain_whose_folder_holds_a_class_is_initialized(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n" + _STRICT_DOMAIN + "\nclass Order(Aggregate):\n    pass\n```\n",
    )
    assert _run(tmp_path, [page], bases)[0]["failure"] == (
        "init: RuntimeError: init ran"
    )


def test_a_block_uses_the_names_the_upgrade_command_imports(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n"
        "class Payment(Aggregate):\n"
        "    paid_at: datetime.datetime | None = None\n"
        "    amount: decimal.Decimal | None = field(\n"
        "        precision=9, scale=2, default=None\n"
        "    )\n"
        "    details: dict[str, Any] = field(default_factory=dict)\n"
        "```\n",
    )
    assert _run(tmp_path, [page], bases)[0]["failure"] is None


def test_a_block_that_uses_an_unimported_name_fails(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n"
        "class Payment(Aggregate):\n"
        "    reference: UUID | None = None\n"
        "```\n",
    )
    assert _run(tmp_path, [page], bases)[0]["failure"] == (
        "line 2: NameError: name 'UUID' is not defined"
    )


def test_value_object_names_the_base(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n"
        "class Address(ValueObject):\n"
        "    city: str | None = None\n"
        "\n"
        "class Customer(Aggregate):\n"
        "    address: Address | None = None\n"
        "```\n"
        "\n"
        "```python\n"
        "import protean\n"
        "assert ValueObject is protean.ValueObject\n"
        "```\n",
    )
    assert _run(tmp_path, [page], bases)[0]["failure"] is None


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("domain = Domain(name='Shop')", True),
        ("import protean\nshop = protean.Domain()", True),
        ("domain = Domain (name='Shop')", True),
        ("class Strict(Domain):\n    pass", False),
        ("# domain = Domain(name='Shop')", False),
        ("text = 'Domain(name=\"Shop\")'", False),
        ("shop = MyDomain(name='Shop')", False),
        ("def broken(:\n    Domain(", False),
    ],
)
def test_builds_domain_finds_a_domain_call_outside_comments_and_strings(
    source, expected
):
    assert builds_domain(source) is expected


def _domains(tmp_path: Path, page: str = "page.md") -> dict[str, dict]:
    return {domain["name"]: domain for domain in read_domains(tmp_path)[page]}


def test_two_pages_in_one_folder_each_declare_and_build_an_order(tmp_path, bases):
    source = (
        "```python\n"
        "class Order(Aggregate):\n"
        "    name: str | None = None\n"
        "\n"
        "domain.init()\n"
        "with domain.domain_context():\n"
        "    assert Order(name='A').name == 'A'\n"
        "```\n"
    )
    first = _write(tmp_path, source, name="guide/first.md")
    second = _write(tmp_path, source, name="guide/second.md")

    assert _run(tmp_path, [first, second], bases) == [
        {"file": "guide/first.md", "failure": None, "not_run": []},
        {"file": "guide/second.md", "failure": None, "not_run": []},
    ]


def test_a_class_on_a_page_with_no_domain_joins_the_prelude_domain(tmp_path, bases):
    # The block's ``__file__`` lies in the page's temporary folder, so the
    # block fails unless the prelude domain is rooted there.
    page = _write(
        tmp_path,
        "```python\n"
        "import os\n"
        "assert domain.root_path == os.path.dirname(__file__)\n"
        "class Order(Aggregate):\n"
        "    name: str | None = None\n"
        "```\n",
    )

    assert _run(tmp_path, [page], bases)[0]["failure"] is None
    (prelude,) = read_domains(tmp_path)["page.md"]
    assert prelude["elements"] == ["Order"]
    assert not prelude["root"].startswith(str(tmp_path))


def test_a_class_after_a_domain_block_joins_that_domain(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n"
        "domain = Domain(name='Shop')\n"
        "```\n"
        "```python\n"
        "class Order(Aggregate):\n"
        "    name: str | None = None\n"
        "```\n",
    )

    assert _run(tmp_path, [page], bases)[0]["failure"] is None
    domains = _domains(tmp_path)
    assert domains["Shop"]["elements"] == ["Order"]
    assert domains["Snippet0"]["elements"] == []


def test_each_domain_block_owns_the_order_it_declares(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n"
        "shop = Domain(name='Shop')\n"
        "class Order(Aggregate):\n"
        "    name: str | None = None\n"
        "```\n"
        "```python\n"
        "billing = Domain(name='Billing')\n"
        "class Order(Aggregate):\n"
        "    total: int | None = None\n"
        "```\n",
    )

    assert _run(tmp_path, [page], bases)[0]["failure"] is None
    domains = _domains(tmp_path)
    assert domains["Shop"]["elements"] == ["Order"]
    assert domains["Billing"]["elements"] == ["Order"]
    assert domains["Shop"]["root"] != domains["Billing"]["root"]
    # The second block's code starts at line 7.
    assert domains["Shop"]["closed_before"] == 7
    assert domains["Billing"]["closed_before"] is None


def test_a_block_with_no_domain_joins_the_latest_domain(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\nshop = Domain(name='Shop')\n```\n"
        "```python\nbilling = Domain(name='Billing')\n```\n"
        "```python\n"
        "class Invoice(Aggregate):\n"
        "    total: int | None = None\n"
        "```\n",
    )

    assert _run(tmp_path, [page], bases)[0]["failure"] is None
    domains = _domains(tmp_path)
    assert domains["Billing"]["elements"] == ["Invoice"]
    assert domains["Shop"]["elements"] == []


def test_classes_before_the_first_domain_block_join_the_prelude(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n"
        "class Order(Aggregate):\n"
        "    name: str | None = None\n"
        "```\n"
        "```python\n"
        "shop = Domain(name='Shop')\n"
        "class Customer(Aggregate):\n"
        "    name: str | None = None\n"
        "```\n",
    )

    assert _run(tmp_path, [page], bases)[0]["failure"] is None
    domains = _domains(tmp_path)
    assert domains["Snippet0"]["elements"] == ["Order"]
    assert domains["Snippet0"]["closed_before"] == 6
    assert domains["Shop"]["elements"] == ["Customer"]


def test_a_block_that_builds_two_domains_fails_at_init(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n"
        "shop = Domain(name='Shop')\n"
        "billing = Domain(name='Billing')\n"
        "\n"
        "class Order(Aggregate):\n"
        "    pass\n"
        "```\n",
    )

    failure = _run(tmp_path, [page], bases)[0]["failure"]

    assert failure.startswith("init: IncorrectUsageError: ")
    assert "Shop" in failure


def test_a_page_left_open_is_rolled_back_and_torn_down_before_the_next_page(
    tmp_path, bases
):
    opener = _write(
        tmp_path,
        "```python\n"
        "import builtins\n"
        "builtins.closed = []\n"
        "domain.teardown_domain_context(lambda exc: builtins.closed.append('ctx'))\n"
        "domain.init()\n"
        "domain.domain_context().push()\n"
        "builtins.leaked = UnitOfWork()\n"
        "builtins.leaked.start()\n"
        "```\n",
        name="a.md",
    )
    reader = _write(
        tmp_path,
        "```python\n"
        "import builtins\n"
        "assert not builtins.leaked.in_progress\n"
        "assert builtins.closed == ['ctx'], builtins.closed\n"
        "```\n",
        name="b.md",
    )
    assert _run(tmp_path, [opener, reader], bases) == [
        {"file": "a.md", "failure": None, "not_run": []},
        {"file": "b.md", "failure": None, "not_run": []},
    ]


# The closing tests combine three inputs. These are the result of the page's
# own blocks (passed, raised or timed out), what the page left open, and how
# closing behaves. Every combination must give the page one result and leave nothing
# open for the next page. A page times out by sending the runner's signal, and
# reaches the hard limit by running the watchdog's function, so no case waits.
# The limit is only for a page that hangs by mistake.
CLOSE_TIMEOUT = 30.0
TIME_OUT = "signal.raise_signal(signal.SIGALRM)"
# The runner stops a block's timer before it closes what the page left open, so a
# running timer here is the one that closing started.
TIMER_RUNS = "assert signal.getitimer(signal.ITIMER_REAL)[0] > 0"

LEFT_OPEN = {
    "nothing": "",
    "a unit of work": (
        "class LeftOpen(UnitOfWork):\n"
        "    def rollback(self):\n"
        "        close()\n"
        "        super().rollback()\n"
        "\n"
        "domain.init()\n"
        "with domain.domain_context():\n"
        "    LeftOpen().start()\n"
    ),
    "a domain context": (
        "domain.teardown_domain_context(close)\ndomain.domain_context().push()\n"
    ),
}
LEFT_OPEN["both"] = (
    LEFT_OPEN["a unit of work"] + "domain.teardown_domain_context(close)\n"
    "domain.domain_context().push()\n"
)

# Each entry gives the body of ``close``, the page's failure when its blocks
# pass, and whether that failure replaces a block's failure.
CLOSING = {
    "closes": ("pass", None, False),
    "raises": (
        "raise RuntimeError('close broke')",
        "cleanup: RuntimeError: close broke",
        False,
    ),
    "exits": (
        "raise SystemExit('close exited')",
        "cleanup: SystemExit: close exited",
        False,
    ),
    "hangs": (
        f"{TIMER_RUNS}\n    {TIME_OUT}",
        f"cleanup: timed out after {CLOSE_TIMEOUT} seconds",
        False,
    ),
    "catches the timeout": (
        (
            f"{TIMER_RUNS}\n    try:\n        {TIME_OUT}\n"
            "    except BaseException:\n"
            "        [watchdog] = [\n"
            "            thread\n"
            "            for thread in threading.enumerate()\n"
            # The watchdog of the page before may still be stopping.
            "            if isinstance(thread, threading.Timer)\n"
            "            and not thread.finished.is_set()\n"
            "        ]\n"
            "        watchdog.function(*watchdog.args)"
        ),
        (
            f"cleanup: still running at {CLOSE_TIMEOUT * 2} seconds, past the "
            f"{CLOSE_TIMEOUT}-second timeout; the runner stopped it"
        ),
        True,
    ),
}

BLOCKS = {
    "pass": "x = 1",
    "raise": "raise ValueError('block broke')",
    "time out": TIME_OUT,
}

READER = (
    "```python\n"
    "from protean.utils.globals import current_domain, current_uow\n"
    "assert not current_uow, 'a unit of work is still open'\n"
    "assert not current_domain, current_domain.name\n"
    "```\n"
)


def _close_page(left_open: str, closing: str, block: str) -> str:
    setup = (
        "import signal\nimport threading\n\ndef close(*args):\n    "
        + CLOSING[closing][0]
        + "\n\n"
        + LEFT_OPEN[left_open]
    )
    return (
        f"```python\n{setup}```\n"
        f"```python\n{BLOCKS[block]}\n```\n"
        "```python\nlater = 1\n```\n"
    )


CLOSE_CASES = [
    (left_open, closing, block)
    for left_open in LEFT_OPEN
    for closing in (CLOSING if left_open != "nothing" else ["closes"])
    for block in BLOCKS
]


@pytest.mark.skipif(
    not hasattr(signal, "setitimer"), reason="the close timeout needs SIGALRM"
)
def test_closing_what_a_page_left_open_gives_one_result_and_leaves_nothing_open(
    tmp_path, bases
):
    pages = []
    expected = []
    for number, (left_open, closing, block) in enumerate(CLOSE_CASES):
        name = f"{left_open} {closing} {block}".replace(" ", "-")
        text = _close_page(left_open, closing, block)
        pages.append(_write(tmp_path, text, f"{number}-{name}.md"))
        pages.append(_write(tmp_path, READER, f"{number}-{name}-next.md"))
        _, middle, last = extract_blocks(text)
        block_failure, block_not_run = None, []
        if block == "raise":
            block_failure = f"line {middle.line}: ValueError: block broke"
            block_not_run = [last.line]
        elif block == "time out":
            block_failure = (
                f"line {middle.line}: timed out after {CLOSE_TIMEOUT} seconds"
            )
            block_not_run = [last.line]
        _, close_failure, replaces = CLOSING[closing]
        if block_failure is None or replaces:
            failure = close_failure
        else:
            failure = block_failure
        expected.append(
            {
                "file": f"{number}-{name}.md",
                "failure": failure,
                "not_run": block_not_run if failure is not None else [],
            }
        )
        expected.append(
            {"file": f"{number}-{name}-next.md", "failure": None, "not_run": []}
        )
    assert _run(tmp_path, pages, bases, timeout=CLOSE_TIMEOUT) == expected


def test_closing_a_domain_context_pushed_twice_runs_its_teardown(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n"
        "def close(*args):\n"
        "    raise RuntimeError('teardown ran')\n"
        "\n"
        "domain.teardown_domain_context(close)\n"
        "twice = domain.domain_context()\n"
        "twice.push()\n"
        "twice.push()\n"
        "```\n",
        "a.md",
    )
    after = _write(tmp_path, READER, "b.md")
    assert _run(tmp_path, [page, after], bases) == [
        {
            "file": "a.md",
            "failure": "cleanup: RuntimeError: teardown ran",
            "not_run": [],
        },
        {"file": "b.md", "failure": None, "not_run": []},
    ]


def test_an_allowlisted_page_that_passes_says_to_remove_the_entry(tmp_path, bases):
    page = _write(tmp_path, "```python\nx = 1\n```\n")
    (result,) = _run(tmp_path, [page], bases)
    assert evaluate_one(result, frozenset({"page.md"})) == [
        "page.md: every block passes; remove 'page.md' from the allowlist"
    ]


@pytest.mark.skipif(
    not hasattr(signal, "setitimer"), reason="the per-page timeout needs SIGALRM"
)
def test_a_page_past_the_timeout_is_reported_and_the_next_page_runs(tmp_path, bases):
    slow = _write(tmp_path, "```python\nimport time\ntime.sleep(30)\n```\n", "a.md")
    after = _write(tmp_path, "```python\nraise ValueError('b ran')\n```\n", "b.md")
    assert _run(tmp_path, [slow, after], bases, timeout=0.5) == [
        {
            "file": "a.md",
            "failure": "line 2: timed out after 0.5 seconds",
            "not_run": [],
        },
        {"file": "b.md", "failure": "line 2: ValueError: b ran", "not_run": []},
    ]


def test_the_per_file_timeout_is_thirty_seconds():
    assert FILE_TIMEOUT == 30.0


def test_the_first_page_to_initialize_a_domain_loads_no_adapters(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n"
        "import sys\n"
        "before = set(sys.modules)\n"
        "domain.init()\n"
        "loaded = sorted(m for m in set(sys.modules) - before"
        " if m.startswith('protean.adapters'))\n"
        "assert not loaded, loaded\n"
        "```\n",
    )
    assert _run(tmp_path, [page], bases) == [
        {"file": "page.md", "failure": None, "not_run": []}
    ]


def test_a_page_that_catches_the_timeout_is_stopped_and_the_next_page_runs(
    tmp_path, bases
):
    stuck = _write(
        tmp_path,
        "```python\n"
        "import time\n"
        "while True:\n"
        "    try:\n"
        "        time.sleep(10)\n"
        "    except BaseException:\n"
        "        pass\n"
        "```\n"
        "```python\nlater = 1\n```\n",
        "a.md",
    )
    after = _write(tmp_path, "```python\nraise ValueError('b ran')\n```\n", "b.md")
    assert _run(tmp_path, [stuck, after], bases, timeout=0.5) == [
        {
            "file": "a.md",
            "failure": (
                "line 2: still running at 1.0 seconds, past the 0.5-second "
                "timeout; the runner stopped it"
            ),
            "not_run": [10],
        },
        {"file": "b.md", "failure": "line 2: ValueError: b ran", "not_run": []},
    ]


def test_a_page_that_crashes_the_runner_is_reported_and_the_next_page_runs(
    tmp_path, bases
):
    first = _write(tmp_path, "```python\nfirst = 1\n```\n", "a.md")
    crash = _write(
        tmp_path,
        "```python\nimport os\nos._exit(5)\n```\n```python\nlater = 1\n```\n",
        "b.md",
    )
    after = _write(tmp_path, "```python\nraise ValueError('c ran')\n```\n", "c.md")
    results = _run(tmp_path, [first, crash, after], bases)
    assert [r["file"] for r in results] == ["a.md", "b.md", "c.md"]
    assert results[0]["failure"] is None
    assert results[1]["failure"].startswith("line 2: the runner crashed (exit 5)")
    assert results[1]["not_run"] == [6]
    assert results[2] == {
        "file": "c.md",
        "failure": "line 2: ValueError: c ran",
        "not_run": [],
    }


LINGERING = (
    "```python\n"
    "import threading, time\n"
    "threading.Thread(target=time.sleep, args=(600,), name='sleeper').start()\n"
    "```\n"
)


def test_a_page_that_leaves_a_thread_running_fails_at_cleanup(tmp_path, bases):
    page = _write(tmp_path, LINGERING, "a.md")
    assert _run(tmp_path, [page], bases, shutdown_timeout=0) == [
        {
            "file": "a.md",
            "failure": "cleanup: thread sleeper is still running",
            "not_run": [],
        }
    ]


def test_only_the_page_that_left_a_thread_running_fails(tmp_path, bases):
    lingering = _write(tmp_path, LINGERING, "a.md")
    after = _write(tmp_path, "```python\nvalue = 1\n```\n", "b.md")
    assert _run(tmp_path, [lingering, after], bases, shutdown_timeout=0) == [
        {
            "file": "a.md",
            "failure": "cleanup: thread sleeper is still running",
            "not_run": [],
        },
        {"file": "b.md", "failure": None, "not_run": []},
    ]


@pytest.mark.parametrize(
    "start",
    [
        "threading.Thread(target=time.sleep, args=(600,), daemon=True).start()",
        (
            "thread = threading.Thread(target=time.sleep, args=(0.01,))\n"
            "thread.start()\n"
            "thread.join()"
        ),
    ],
    ids=["daemon", "joined"],
)
def test_a_daemon_or_finished_thread_passes(tmp_path, bases, start):
    page = _write(
        tmp_path, f"```python\nimport threading, time\n{start}\n```\n", "a.md"
    )
    assert _run(tmp_path, [page], bases) == [
        {"file": "a.md", "failure": None, "not_run": []}
    ]


def test_a_thread_joined_by_a_teardown_callback_passes(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n"
        "import threading, time\n"
        "stop = threading.Event()\n"
        "thread = threading.Thread(target=stop.wait, args=(600,))\n"
        "thread.start()\n"
        "def finish(exc):\n"
        "    stop.set()\n"
        "    thread.join()\n"
        "domain.teardown_domain_context(finish)\n"
        "domain.domain_context().push()\n"
        "```\n",
        "a.md",
    )
    assert _run(tmp_path, [page], bases) == [
        {"file": "a.md", "failure": None, "not_run": []}
    ]


def test_a_block_failure_before_a_thread_check_keeps_the_block_failure(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n"
        "import threading, time\n"
        "threading.Thread(target=time.sleep, args=(600,), name='sleeper').start()\n"
        "raise ValueError('boom')\n"
        "```\n",
        "a.md",
    )
    assert _run(tmp_path, [page], bases, shutdown_timeout=0) == [
        {"file": "a.md", "failure": "line 2: ValueError: boom", "not_run": []}
    ]


def test_a_child_that_exits_badly_after_every_result_fails_the_run(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\nimport atexit, os\natexit.register(os._exit, 3)\n```\n",
        "a.md",
    )
    with pytest.raises(AssertionError, match=r"stopped after its last file \(exit 3\)"):
        _run(tmp_path, [page], bases)


def test_a_page_names_every_thread_it_left_running(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n"
        "import threading, time\n"
        "threading.Thread(target=time.sleep, args=(600,), name='one').start()\n"
        "threading.Thread(target=time.sleep, args=(600,), name='two').start()\n"
        "```\n",
        "a.md",
    )
    assert _run(tmp_path, [page], bases, shutdown_timeout=0) == [
        {
            "file": "a.md",
            "failure": (
                "cleanup: thread one is still running; thread two is still running"
            ),
            "not_run": [],
        }
    ]


def test_a_page_that_replaces_threading_enumerate_still_fails(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n"
        "import threading, time\n"
        "threading.Thread(target=time.sleep, args=(600,), name='sleeper').start()\n"
        "threading.enumerate = lambda: []\n"
        "```\n",
        "a.md",
    )
    assert _run(tmp_path, [page], bases, shutdown_timeout=0) == [
        {
            "file": "a.md",
            "failure": "cleanup: thread sleeper is still running",
            "not_run": [],
        }
    ]


def test_a_thread_whose_name_raises_is_still_reported(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n"
        "import threading, time\n"
        "class Odd(threading.Thread):\n"
        "    @property\n"
        "    def name(self):\n"
        "        raise RuntimeError('no name')\n"
        "Odd(target=time.sleep, args=(600,)).start()\n"
        "```\n",
        "a.md",
    )
    [result] = _run(tmp_path, [page], bases, shutdown_timeout=0)
    assert result["file"] == "a.md"
    assert re.fullmatch(
        r"cleanup: thread <_dx_snippet_0_0_\.Odd object at 0x[0-9a-f]+> is still running",
        result["failure"],
    )


# Page A's thread starts a non-daemon thread once page B's module exists, and
# page B waits for that thread, so the thread starts while page B runs.
SPAWNS_LATER = (
    "```python\n"
    "import sys, threading, time\n"
    "def spawn():\n"
    "    while '_dx_snippet_1_0_' not in sys.modules:\n"
    "        time.sleep(0.01)\n"
    "    threading.Thread(\n"
    "        target=time.sleep, args=(600,), name='child-of-a', daemon=False\n"
    "    ).start()\n"
    "threading.Thread(target=spawn, name='spawner', daemon={daemon}).start()\n"
    "```\n"
)
SLEEPS = (
    "```python\n"
    "import threading, time\n"
    "while not any(t.name == 'child-of-a' for t in threading.enumerate()):\n"
    "    time.sleep(0.01)\n"
    "```\n"
)


def test_a_thread_started_by_a_page_thread_is_not_blamed_on_the_next_page(
    tmp_path, bases
):
    first = _write(tmp_path, SPAWNS_LATER.format(daemon=False), "a.md")
    second = _write(tmp_path, SLEEPS, "b.md")
    assert _run(tmp_path, [first, second], bases, shutdown_timeout=0) == [
        {
            "file": "a.md",
            "failure": "cleanup: thread spawner is still running",
            "not_run": [],
        },
        {"file": "b.md", "failure": None, "not_run": []},
    ]


def test_a_passing_page_whose_thread_starts_one_later_fails_the_run(tmp_path, bases):
    first = _write(tmp_path, SPAWNS_LATER.format(daemon=True), "a.md")
    second = _write(tmp_path, SLEEPS, "b.md")
    with pytest.raises(
        AssertionError, match=r"exit 87; .*; still running: a\.md: thread child-of-a"
    ):
        _run(tmp_path, [first, second], bases, shutdown_timeout=0)


# Holds ``shutdown_timer``, which the pages below import.
SNIPPET_MODULES = Path(__file__).parent / "snippet_modules"


def test_a_failed_page_thread_does_not_hide_a_thread_started_after_the_last_page(
    tmp_path, bases
):
    # Page B's thread starts its child once the report is closed, after the
    # runner's last check for threads, while page A's thread still runs.
    lingering = _write(tmp_path, LINGERING, "a.md")
    spawns_at_shutdown = _write(
        tmp_path,
        "```python\n"
        "import threading, time\n"
        "from shutdown_timer import wait_before_counting\n"
        "closed, spawned = threading.Event(), threading.Event()\n"
        "def spawn():\n"
        "    closed.wait()\n"
        "    threading.Thread(target=time.sleep, args=(600,), daemon=False).start()\n"
        "    spawned.set()\n"
        "def wait():\n"
        "    closed.set()\n"
        "    spawned.wait()\n"
        "wait_before_counting(wait)\n"
        "threading.Thread(target=spawn, daemon=True).start()\n"
        "```\n",
        "b.md",
    )
    with pytest.raises(AssertionError, match=r"\(exit 87; its shutdown was still"):
        _run(
            tmp_path,
            [lingering, spawns_at_shutdown],
            bases,
            shutdown_timeout=0,
            pythonpath=[SNIPPET_MODULES],
        )


def test_a_page_that_leaves_a_thread_does_not_hide_a_bad_exit(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\n"
        "import atexit, os, threading, time\n"
        "threading.Thread(target=time.sleep, args=(0.3,)).start()\n"
        "atexit.register(os._exit, 3)\n"
        "```\n",
        "a.md",
    )
    with pytest.raises(AssertionError, match=r"stopped after its last file \(exit 3\)"):
        _run(tmp_path, [page], bases)


def test_a_finished_page_thread_does_not_hide_a_hung_shutdown(tmp_path, bases):
    # The thread is still running at cleanup but finishes before the shutdown,
    # so the atexit handler, not the thread, is what the watchdog ends.
    page = _write(
        tmp_path,
        "```python\n"
        "import atexit, threading, time\n"
        "from shutdown_timer import wait_before_counting\n"
        "finish, hanging = threading.Event(), threading.Event()\n"
        "threading.Thread(target=finish.wait).start()\n"
        "def hang():\n"
        "    hanging.set()\n"
        "    time.sleep(600)\n"
        "atexit.register(hang)\n"
        "def wait():\n"
        "    finish.set()\n"
        "    hanging.wait()\n"
        "wait_before_counting(wait)\n"
        "```\n",
        "a.md",
    )
    with pytest.raises(AssertionError, match=r"\(exit 87; its shutdown was still"):
        _run(tmp_path, [page], bases, shutdown_timeout=0, pythonpath=[SNIPPET_MODULES])


@pytest.mark.parametrize(
    ("shutdown_timeout", "limit"), [(None, 60.0), (0, 0), (200.0, 200.0)]
)
def test_the_child_and_its_parent_use_the_shutdown_limit(
    tmp_path, bases, monkeypatch, shutdown_timeout, limit
):
    # The page swaps in a timer that records its interval and never fires. The
    # runner starts its shutdown timer last.
    intervals = tmp_path / "intervals"
    page = _write(
        tmp_path,
        "```python\n"
        "import threading\n"
        "class Recorder(threading.Timer):\n"
        "    def __init__(self, interval, *args, **kwargs):\n"
        f"        with open({str(intervals)!r}, 'a') as file:\n"
        "            print(interval, file=file)\n"
        "        super().__init__(600, *args, **kwargs)\n"
        "threading.Timer = Recorder\n"
        "```\n",
        "a.md",
    )
    budgets = []
    real_run = subprocess.run

    def recording_run(*args, **kwargs):
        budgets.append(kwargs["timeout"])
        return real_run(*args, **kwargs)

    monkeypatch.setattr(subprocess, "run", recording_run)

    assert _run(tmp_path, [page], bases, shutdown_timeout=shutdown_timeout) == [
        {"file": "a.md", "failure": None, "not_run": []}
    ]
    [cleanup, shutdown] = map(float, intervals.read_text().splitlines())
    assert cleanup == 60.0
    assert shutdown == limit
    # The page may use its 60 second hard limit for its blocks and again for its
    # cleanup. The parent allows 60 seconds more than the child's own limits.
    assert budgets == [2 * 60 + limit + 60]


def test_a_shutdown_that_never_finishes_fails_the_run(tmp_path, bases):
    page = _write(
        tmp_path,
        "```python\nimport atexit, time\natexit.register(time.sleep, 600)\n```\n",
        "a.md",
    )
    started = time.monotonic()
    with pytest.raises(
        AssertionError,
        match=(
            r"\(exit 87; its shutdown was still running at 1\.0 seconds "
            r"and the runner ended it\)"
        ),
    ):
        _run(tmp_path, [page], bases, timeout=0.5)
    assert time.monotonic() - started < 10
