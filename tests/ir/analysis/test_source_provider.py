import ast
import builtins
import importlib
import importlib.util
import io
import logging
import os
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

from protean import Domain
from protean.ir.analysis import SourceProvider
from protean.ir.analysis import source_provider as source_provider_module
from protean.ir.builder import IRBuilder

pytestmark = pytest.mark.no_test_domain

REAL_MODULE = "tests.ir.support.infra_import_domain"


def _write(path: Path, content: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _build_package(tmp_path: Path, package: str) -> Path:
    """Build a package tree that covers every enumeration rule, and return its directory."""
    root = tmp_path / package
    _write(root / "__init__.py")
    _write(root / "models.py", "VALUE = 1\n")
    _write(root / "notes.txt", "not python")
    (root / "weird.py").mkdir(parents=True)
    _write(root / "sub" / "__init__.py")
    _write(root / "sub" / "thing.py", "VALUE = 2\n")
    _write(root / "nested" / "__init__.py")
    _write(root / "nested" / "domain.toml", "")
    _write(root / "__pycache__" / "junk.py", "VALUE = 3\n")
    return root


def _provider_for(root: Path, name: str = "SourceTest") -> SourceProvider:
    return SourceProvider(Domain(name=name, root_path=str(root)))


def _importable(tmp_path: Path, monkeypatch, package: str, **files: bytes) -> str:
    """Write an importable one-module package and return the module name."""
    root = tmp_path / package
    _write(root / "__init__.py")
    for filename, content in files.items():
        (root / f"{filename}.py").write_bytes(content)
    monkeypatch.syspath_prepend(str(tmp_path))
    importlib.invalidate_caches()
    return package


@pytest.fixture
def provider(tmp_path):
    """Return a provider over an empty directory, for ``tree()`` tests that never walk the package."""
    return _provider_for(tmp_path)


class TestParseCache:
    def test_same_tree_object_is_returned_and_parsed_once(self, provider):
        first = provider.tree(REAL_MODULE)
        second = provider.tree(REAL_MODULE)

        assert isinstance(first, ast.Module)
        # A second parse would build a new object.
        assert first is second

    def test_failed_lookup_is_cached_too(self, provider, monkeypatch):
        calls = []
        real_find_spec = source_provider_module.find_spec

        def counting_find_spec(name, *args, **kwargs):
            calls.append(name)
            return real_find_spec(name, *args, **kwargs)

        monkeypatch.setattr(source_provider_module, "find_spec", counting_find_spec)

        assert provider.tree("no_such_module_at_all") is None
        assert provider.tree("no_such_module_at_all") is None
        assert calls == ["no_such_module_at_all"]

    def test_cache_is_per_provider(self, provider, tmp_path):
        # A later build in the same process must read a module edited since the
        # first build.
        other = _provider_for(tmp_path, name="SourceTestOther")

        assert provider.tree(REAL_MODULE) is not other.tree(REAL_MODULE)

    def test_origin_reports_the_file_the_tree_came_from(self, provider):
        origin = provider.origin(REAL_MODULE)

        assert origin is not None
        assert origin.endswith(os.path.join("support", "infra_import_domain.py"))

    def test_origin_is_none_when_the_module_does_not_resolve(self, provider):
        assert provider.origin("definitely_not_a_module") is None

    def test_origin_is_reported_even_when_the_file_does_not_parse(
        self, tmp_path, monkeypatch
    ):
        package = _importable(tmp_path, monkeypatch, "originbadpkg", bad=b"def (:\n")
        provider = _provider_for(tmp_path)

        assert provider.tree(f"{package}.bad") is None
        assert provider.origin(f"{package}.bad") == str(tmp_path / package / "bad.py")


# Unreadable source must not abort a diagnostics pass. A module whose source
# cannot be found, read or parsed gives ``None``.
class TestFailOpen:
    def test_module_whose_parent_is_not_a_package(self, provider):
        # ``os`` is a module, not a package, so find_spec raises here.
        assert provider.tree("os.no_such_sub") is None

    def test_a_parent_package_whose_init_raises(self, tmp_path, monkeypatch, caplog):
        root = tmp_path / "raisinginitpkg"
        _write(root / "__init__.py", "raise RuntimeError('parent __init__ blew up')\n")
        _write(root / "mod.py", "VALUE = 1\n")
        monkeypatch.syspath_prepend(str(tmp_path))
        importlib.invalidate_caches()

        # Locating ``raisinginitpkg.mod`` imports ``raisinginitpkg`` first.
        with caplog.at_level(
            logging.DEBUG, logger="protean.ir.analysis.source_provider"
        ):
            assert _provider_for(tmp_path).tree("raisinginitpkg.mod") is None

        assert (
            "Cannot locate module raisinginitpkg.mod: "
            "RuntimeError('parent __init__ blew up')"
        ) in caplog.text

    def test_unexpected_read_error_reaches_the_caller(self, provider, monkeypatch):
        # Only a read, decode or parse failure means "no tree".

        class BrokenPath:
            def __init__(self, path):
                self.path = path

            def read_bytes(self):
                raise TypeError("not a readable path")

        provider.modules()
        monkeypatch.setattr(source_provider_module, "Path", BrokenPath)

        with pytest.raises(TypeError, match="not a readable path"):
            provider.tree(REAL_MODULE)

    @pytest.mark.parametrize(
        "module_name",
        [
            pytest.param("sys", id="built-in"),
            pytest.param(
                "__hello__",
                id="frozen",
                # Debug builds and ``-X frozen_modules=off`` load it from a file.
                marks=pytest.mark.skipif(
                    importlib.util.find_spec("__hello__").origin != "frozen",
                    reason="__hello__ is not frozen in this interpreter",
                ),
            ),
            pytest.param("namespacepkg", id="namespace-package"),
        ],
    )
    def test_module_without_a_file_origin_is_never_opened(
        self, tmp_path, monkeypatch, module_name
    ):
        """A built-in module reports ``built-in`` and a frozen one ``frozen`` as its origin.

        Neither origin is a path, so the provider must not read files of those
        names in the working directory as the module's tree. A namespace
        package has no origin at all.
        """
        (tmp_path / "namespacepkg").mkdir()
        _write(tmp_path / "built-in", "VALUE = 1\n")
        _write(tmp_path / "frozen", "VALUE = 1\n")
        monkeypatch.chdir(tmp_path)
        monkeypatch.syspath_prepend(str(tmp_path))
        importlib.invalidate_caches()
        provider = _provider_for(tmp_path)

        assert provider.tree(module_name) is None
        assert provider.origin(module_name) is None

    def test_module_inside_a_zip_archive_has_no_readable_file(
        self, tmp_path, monkeypatch
    ):
        """A module imported from a zip archive reports a path inside the archive, which cannot be read from disk."""
        archive = tmp_path / "bundle.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("zippedpkg/__init__.py", "")
            bundle.writestr("zippedpkg/mod.py", "VALUE = 1\n")
        monkeypatch.syspath_prepend(str(archive))
        importlib.invalidate_caches()
        provider = _provider_for(tmp_path)

        assert provider.tree("zippedpkg.mod") is None
        assert provider.origin("zippedpkg.mod") == os.path.join(
            str(archive), "zippedpkg", "mod.py"
        )

    @pytest.mark.parametrize(
        "source",
        [
            pytest.param(b"VALUE = 1\x00\n", id="nul-byte"),
            pytest.param(b"VALUE = '\xff\xfe'\n", id="undecodable"),
            # Exhausts the parser (``MemoryError``), which is neither an
            # ``OSError`` nor a ``SyntaxError``.
            pytest.param(
                ("x = " + "not " * 50000 + "1\n").encode(), id="parser-exhaustion"
            ),
        ],
    )
    def test_source_that_does_not_parse(self, tmp_path, monkeypatch, source):
        package = _importable(tmp_path, monkeypatch, "unparseablepkg", bad=source)

        assert _provider_for(tmp_path).tree(f"{package}.bad") is None


# Under a plain UTF-8 assumption, a module with a BOM or a coding declaration
# would yield no tree, and every rule would report nothing for it.
class TestSourceEncoding:
    @pytest.mark.parametrize(
        "source",
        [
            pytest.param(b"\xef\xbb\xbfimport os\n", id="utf8-bom"),
            pytest.param(
                b"# -*- coding: latin-1 -*-\nimport os\nS = 'caf\xe9'\n",
                id="pep263-coding-declaration",
            ),
        ],
    )
    def test_declared_encoding_is_honoured(self, tmp_path, monkeypatch, source):
        package = _importable(tmp_path, monkeypatch, "encodedpkg", mod=source)

        tree = _provider_for(tmp_path).tree(f"{package}.mod")

        assert tree is not None
        assert [n.names[0].name for n in tree.body if isinstance(n, ast.Import)] == [
            "os"
        ]


class TestEnumeration:
    def test_lists_package_modules(self, tmp_path):
        """The exact, sorted list leaves out ``__pycache__``, non-Python files, a directory named like a module and a nested domain."""
        root = _build_package(tmp_path, "enumpkg")

        assert _provider_for(root).modules() == (
            "enumpkg",
            "enumpkg.models",
            "enumpkg.sub",
            "enumpkg.sub.thing",
        )

    def test_a_file_named_only_py_is_not_a_module(self, tmp_path):
        root = tmp_path / "dotpypkg"
        _write(root / "__init__.py")
        _write(root / ".py", "VALUE = 1\n")

        assert _provider_for(root).modules() == ("dotpypkg",)

    @pytest.mark.parametrize(
        "marker", ["domain.toml", ".domain.toml", "pyproject.toml"]
    )
    def test_every_domain_marker_excludes_a_subdirectory(self, tmp_path, marker):
        root = tmp_path / f"marker{marker.replace('.', '')}pkg"
        _write(root / "__init__.py")
        _write(root / "child" / "__init__.py")
        _write(root / "child" / marker, "")

        assert not [m for m in _provider_for(root).modules() if ".child" in m]

    def test_subdirectories_at_every_depth_are_walked(self, tmp_path):
        root = _build_package(tmp_path, "depthpkg")
        _write(root / "sub" / "deeper" / "__init__.py")
        _write(root / "sub" / "deeper" / "leaf.py", "VALUE = 4\n")

        assert "depthpkg.sub.deeper.leaf" in _provider_for(root).modules()

    @pytest.mark.parametrize(
        ("folder", "marker"),
        [("__pycache__", None), (".hidden", None), ("venv", "pyvenv.cfg")],
    )
    def test_a_folder_init_skips_is_not_walked(self, tmp_path, folder, marker):
        root = _build_package(tmp_path, f"skip{folder.strip('._')}pkg")
        _write(root / "sub" / folder / "mod.py", "VALUE = 5\n")
        if marker is not None:
            _write(root / "sub" / folder / marker, "")

        modules = _provider_for(root).modules()

        assert f"{root.name}.sub.thing" in modules
        assert not [m for m in modules if m.endswith(".mod")]

    def test_root_path_given_as_a_file_enumerates_its_directory(self, tmp_path):
        """The ``root_path=__file__`` idiom resolves to the containing package."""
        root = _build_package(tmp_path, "filerootpkg")

        from_file = _provider_for(root / "__init__.py").modules()

        assert from_file == _provider_for(root).modules()
        assert "filerootpkg" in from_file

    def test_relative_root_path_is_resolved_against_the_working_directory(
        self, tmp_path, monkeypatch
    ):
        _build_package(tmp_path, "relativepkg")
        monkeypatch.chdir(tmp_path)

        assert _provider_for(Path("relativepkg")).modules() == (
            "relativepkg",
            "relativepkg.models",
            "relativepkg.sub",
            "relativepkg.sub.thing",
        )

    def test_symlinked_root_keeps_the_name_it_was_given(self, tmp_path):
        """Module names must match the names the domain was loaded under, so a symlinked root is not resolved to its target."""
        real = _build_package(tmp_path, "realpkg")
        alias = tmp_path / "aliaspkg"
        alias.symlink_to(real, target_is_directory=True)

        modules = _provider_for(alias).modules()

        assert modules[0] == "aliaspkg"
        assert not [m for m in modules if m.startswith("realpkg")]

    def test_a_subdirectory_that_vanishes_mid_walk_is_skipped(
        self, tmp_path, monkeypatch
    ):
        root = _build_package(tmp_path, "vanishpkg")
        real_package_directories = source_provider_module._package_directories

        def listed_then_deleted(root_dir):
            directories = real_package_directories(root_dir)
            shutil.rmtree(root_dir / "sub")
            return directories

        monkeypatch.setattr(
            source_provider_module, "_package_directories", listed_then_deleted
        )

        assert _provider_for(root).modules() == ("vanishpkg", "vanishpkg.models")

    @pytest.mark.skipif(
        sys.platform == "win32" or os.geteuid() == 0,
        reason="chmod does not lock a folder for root or on Windows",
    )
    @pytest.mark.parametrize("mode", [0o000, 0o444], ids=oct)
    def test_an_unreadable_subdirectory_is_left_out(self, tmp_path, mode):
        root = _build_package(tmp_path, "lockedpkg")
        locked = root / "locked"
        _write(locked / "mod.py", "VALUE = 6\n")
        _write(locked / "inner" / "deep.py", "VALUE = 7\n")
        locked.chmod(mode)

        try:
            assert _provider_for(root).modules() == (
                "lockedpkg",
                "lockedpkg.models",
                "lockedpkg.sub",
                "lockedpkg.sub.thing",
            )
        finally:
            locked.chmod(0o755)

    def test_missing_root_directory_yields_nothing(self, tmp_path):
        assert _provider_for(tmp_path / "does_not_exist").modules() == ()

    def test_empty_root_path_yields_nothing(self):
        # An empty ``root_path`` could be read as the current directory.
        assert SourceProvider(Domain(name="EmptyRoot", root_path="")).modules() == ()

    def test_the_walk_runs_once_per_provider(self, tmp_path):
        root = _build_package(tmp_path, "memopkg")
        provider = _provider_for(root)

        first = provider.modules()
        # A second walk would build a new tuple.
        assert provider.modules() is first

    def test_enumeration_does_not_parse(self, tmp_path, monkeypatch):
        root = _build_package(tmp_path, "lazypkg")
        parsed = []
        real_parse = SourceProvider._parse

        def counting_parse(path):
            parsed.append(path)
            return real_parse(path)

        monkeypatch.setattr(SourceProvider, "_parse", staticmethod(counting_parse))
        provider = _provider_for(root)

        assert len(provider.modules()) == 4
        assert parsed == []

        # The walk below parses all four modules, so a count of four shows the
        # spy works.
        list(provider.iter_trees())
        assert len(parsed) == 4

    def test_enumeration_opens_no_file(self, tmp_path, monkeypatch):
        root = _build_package(tmp_path, "unreadpkg")
        provider = _provider_for(root)
        opened = []
        real_open = io.open

        def recording_open(file, *args, **kwargs):
            opened.append(file)
            return real_open(file, *args, **kwargs)

        monkeypatch.setattr(io, "open", recording_open)
        monkeypatch.setattr(builtins, "open", recording_open)

        assert len(provider.modules()) == 4
        assert opened == []


class TestIterTrees:
    def test_yields_parsed_modules_in_enumeration_order(self, tmp_path):
        """The package is not on ``sys.path``, because the walk parses files and imports nothing."""
        root = _build_package(tmp_path, "itertreespkg")
        provider = _provider_for(root)

        yielded = list(provider.iter_trees())

        assert len(yielded) > 0, "Expected parsed modules but got none"
        assert [name for name, _ in yielded] == list(provider.modules())
        for _, tree in yielded:
            assert isinstance(tree, ast.Module)

    def test_reads_the_domains_own_file_not_a_module_of_the_same_name(
        self, tmp_path, monkeypatch
    ):
        # An installed package of the same name must not shadow the domain's
        # source, or diagnostics would name the wrong file.
        other = tmp_path / "other"
        _write(other / "shadowpkg" / "__init__.py")
        _write(other / "shadowpkg" / "models.py", "VALUE = 'installed'\n")
        monkeypatch.syspath_prepend(str(other))
        importlib.invalidate_caches()

        mine = tmp_path / "mine"
        _write(mine / "shadowpkg" / "__init__.py")
        _write(mine / "shadowpkg" / "models.py", "VALUE = 'domain'\n")

        trees = dict(_provider_for(mine / "shadowpkg").iter_trees())

        assert ast.literal_eval(trees["shadowpkg.models"].body[0].value) == "domain"

    def test_skips_modules_without_usable_source(self, tmp_path):
        root = tmp_path / "skippkg"
        _write(root / "__init__.py")
        _write(root / "fine.py", "VALUE = 1\n")
        _write(root / "bad.py", "def (:\n")
        provider = _provider_for(root)

        names = [name for name, _ in provider.iter_trees()]

        assert "skippkg.bad" in provider.modules()
        assert names == ["skippkg", "skippkg.fine"]

    def test_an_unparseable_module_does_not_stop_the_walk(self, tmp_path):
        """Source that exhausts the parser must not abort iteration and hide every module after it."""
        root = tmp_path / "bombwalkpkg"
        _write(root / "__init__.py")
        _write(root / "a.py", "VALUE = 1\n")
        (root / "bomb.py").write_bytes(("x = " + "not " * 50000 + "1\n").encode())
        _write(root / "z.py", "VALUE = 2\n")

        names = [name for name, _ in _provider_for(root).iter_trees()]

        assert names == ["bombwalkpkg", "bombwalkpkg.a", "bombwalkpkg.z"]

    def test_reuses_the_parse_cache(self, tmp_path):
        root = _build_package(tmp_path, "reusepkg")
        provider = _provider_for(root)

        first = dict(provider.iter_trees())
        second = dict(provider.iter_trees())

        assert first and first.keys() == second.keys()
        for name, tree in first.items():
            assert tree is second[name]

    def test_tree_reuses_what_the_walk_parsed(self, tmp_path, monkeypatch):
        """The two entry points share one cache when they agree on the file."""
        package = _importable(tmp_path, monkeypatch, "sharedcachepkg", mod=b"V = 1\n")
        provider = _provider_for(tmp_path / package)

        walked = dict(provider.iter_trees())

        assert provider.tree(f"{package}.mod") is walked[f"{package}.mod"]


class TestBuilderIntegration:
    def _domain(self, name):
        domain = Domain(name=name, root_path=".")
        domain.init(traverse=False)
        return domain

    def test_provider_is_not_created_until_it_is_asked_for(self):
        builder = IRBuilder(self._domain("BuilderLazy"))

        assert builder._source is None

    def test_provider_is_memoized_per_builder(self):
        domain = self._domain("BuilderMemo")
        builder = IRBuilder(domain)

        assert builder.source is builder.source
        assert builder.source is not IRBuilder(domain).source


@pytest.fixture(autouse=True)
def _cleanup_temp_packages(tmp_path_factory):
    """Drop the temp packages these tests import from ``sys.modules``.

    A later test in the same process would otherwise get a stale entry. The
    fixture selects entries by their ``__file__`` location, so it deletes nothing
    outside the temp tree.
    """
    basetemp = str(tmp_path_factory.getbasetemp())
    before = set(sys.modules)
    yield
    for name in set(sys.modules) - before:
        origin = getattr(sys.modules[name], "__file__", None)
        if origin and origin.startswith(basetemp):
            del sys.modules[name]
    sys.path_importer_cache.clear()
    importlib.invalidate_caches()
