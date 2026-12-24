import pytest

from protean.cli._source_changes import Owner, OwnerKind, SourceFile, changed_owners

pytestmark = pytest.mark.no_test_domain


def _changes(old: str, new: str) -> list[tuple[str, str]]:
    owners = changed_owners(SourceFile(old), SourceFile(new))
    return [(owner.kind.name, owner.name) for owner in owners]


@pytest.mark.parametrize(
    ("old", "new", "changes"),
    [
        ("x = '''a\n\nb'''", "x = '''a\nb'''", [("MODULE", "")]),
        ("x = '''a \nb'''", "x = '''a\nb'''", [("MODULE", "")]),
        ("import math; x = 1", "import math; x = 2", [("MODULE", "")]),
        ("if True: import os", "if False: import os", [("MODULE", "")]),
        ("import a  # one", "import b  # two", [("IMPORT", "")]),
        (
            "x = 1\ny = 2\ndef f(a=y): pass\nz = 3",
            "x = 1\ndef f(a=y): pass\ny = 2\nz = 3",
            [("MODULE", ""), ("FUNCTION", "f")],
        ),
        ("x = '#a'", "x = '#b'", [("MODULE", "")]),
        ("x = 1", "if y:\n    x = 1", [("MODULE", "")]),
        ("def f(): 'old'", "def f(): 'new'", []),
        ("def f(a='éééé'): 'old'", "def f(a='éééé'): 'new'", []),
        ("def f(a='x'): 'doc'", "def f(a='y'): 'doc'", [("FUNCTION", "f")]),
        ("x = 1\r\n", "x = 1\n", []),
        ("x = '''a\r\nb'''", "x = '''a\nb'''", []),
        ("async def f(): return 1", "async def f(): return 2", [("FUNCTION", "f")]),
        (
            "try: pass\nexcept E:\n    import a",
            "try: pass\nexcept E:\n    import b",
            [("IMPORT", "")],
        ),
        (
            "match x:\n    case 1:\n        def f(): return 1",
            "match x:\n    case 1:\n        def f(): return 2",
            [("FUNCTION", "f")],
        ),
    ],
    ids=[
        "blank line in a string",
        "trailing space in a string",
        "code beside an import",
        "condition of an import",
        "import with a comment",
        "module line that moves past a function",
        "hash in a string",
        "indentation",
        "docstring on the def line",
        "docstring after wide characters",
        "default beside a docstring",
        "line endings",
        "line endings in a string",
        "async function",
        "import in an except block",
        "function in a match case",
    ],
)
def test_only_code_counts_as_a_change(old, new, changes):
    assert _changes(old, new) == changes


@pytest.mark.parametrize(
    ("old", "new", "changes"),
    [
        (
            "def f():\n    def g():\n        return 1",
            "def f():\n    def g():\n        return 2",
            [("FUNCTION", "f")],
        ),
        (
            "def f():\n    import a",
            "def f():\n    import b",
            [("FUNCTION", "f")],
        ),
        (
            "class A:\n    class B:\n        def f(self): return 1",
            "class A:\n    class B:\n        def f(self): return 2",
            [("FUNCTION", "A.B.f")],
        ),
        (
            "class A:\n    import a",
            "class A:\n    import b",
            [("CLASS", "A")],
        ),
        (
            "try:\n    import a\nexcept ImportError:\n    a = None",
            "try:\n    import b\nexcept ImportError:\n    a = None",
            [("IMPORT", "")],
        ),
        (
            "if a:\n    def f(): return 1",
            "if a:\n    def f(): return 2",
            [("FUNCTION", "f")],
        ),
        (
            "@a\nclass A: pass",
            "@b\nclass A: pass",
            [("CLASS", "A")],
        ),
    ],
    ids=[
        "nested function",
        "import in a function",
        "method of a nested class",
        "import in a class",
        "import in a try block",
        "function in an if block",
        "class decorator",
    ],
)
def test_a_line_belongs_to_its_outermost_function_or_innermost_class(old, new, changes):
    assert _changes(old, new) == changes


def test_a_new_function_beside_a_same_decorated_one_is_the_only_change():
    old = "class A:\n    @property\n    def b(self): return 1"
    new = (
        "class A:\n    @property\n    def a(self): return 1\n"
        "    @property\n    def b(self): return 1"
    )

    assert _changes(old, new) == [("DECORATOR", "A.a"), ("FUNCTION", "A.a")]


def test_module_level_code_that_moves_past_a_function_is_a_change():
    old = "x = 1\ndef f(): return x\ny = 1"
    new = "x = 1\ny = 1\ndef f(): return x"

    assert ("MODULE", "") in _changes(old, new)


def test_functions_that_share_a_name_keep_a_body_each():
    source = SourceFile(
        "class A:\n    @property\n    def x(self):\n        return 1\n"
        "    @x.setter\n    def x(self, value):\n        self.y = value"
    )

    assert source.function_bodies == {"A.x": [(4, 4), (7, 7)]}


def test_owners_are_reported_once():
    old = "def f(): return 1\nx = 1\ndef g(): return 1\ny = 1"
    new = "def f(): return 2\nx = 2\ndef g(): return 1\ny = 2"

    assert changed_owners(SourceFile(old), SourceFile(new)) == [
        Owner(OwnerKind.FUNCTION, "f"),
        Owner(OwnerKind.MODULE),
    ]


def test_a_file_that_only_the_tokenizer_refuses_is_a_syntax_error():
    with pytest.raises(SyntaxError):
        SourceFile("x = 1\r\ry = 2\n")
