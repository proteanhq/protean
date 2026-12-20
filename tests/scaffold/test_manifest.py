import json
import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from protean.cli import app
from protean.scaffold.manifest import (
    MANIFEST_VERSION,
    ManifestDriftStatus,
    ProjectLayout,
    ProjectManifest,
    _derive_domain_name,
    check_manifest_drift,
    load_stored_manifest,
    reconcile_manifest,
    write_manifest,
)
from tests.shared import isolated_filesystem

pytestmark = [
    pytest.mark.no_test_domain,
    pytest.mark.usefixtures("no_git_call_per_rendered_file"),
]

runner = CliRunner()

DOMAIN_PY_TEMPLATE = '''"""Domain composition root."""

from protean.domain import Domain

{package} = Domain(name="{domain}")
'''


def _make_project(
    root: Path,
    *,
    package: str = "myproj",
    domain: str = "myproj",
    domain_py: str | None = None,
) -> Path:
    package_dir = root / "src" / package
    package_dir.mkdir(parents=True)
    (package_dir / "__init__.py").write_text("", encoding="utf-8")
    (package_dir / "domain.py").write_text(
        domain_py
        if domain_py is not None
        else DOMAIN_PY_TEMPLATE.format(package=package, domain=domain),
        encoding="utf-8",
    )
    (package_dir / "domain.toml").write_text("debug = true\n", encoding="utf-8")
    (root / "tests").mkdir()
    return root


def test_reconcile_derives_every_field_from_disk(tmp_path: Path) -> None:
    _make_project(tmp_path, package="shopfront", domain="Shopfront")

    manifest = reconcile_manifest(tmp_path)

    assert manifest.manifest_version == MANIFEST_VERSION
    assert manifest.package_name == "shopfront"
    assert manifest.domain_name == "Shopfront"
    assert manifest.layout.composition_root == "src/shopfront/domain.py"
    assert manifest.layout.config_file == "src/shopfront/domain.toml"
    assert manifest.layout.tests_dir == "tests"


def test_reconcile_layout_paths_are_posix_and_relative(tmp_path: Path) -> None:
    _make_project(tmp_path)

    layout = reconcile_manifest(tmp_path).layout

    for path in (layout.composition_root, layout.config_file, layout.tests_dir):
        assert "\\" not in path, "layout paths must be POSIX-normalised"
        assert not os.path.isabs(path), "layout paths must be project-root-relative"


def test_reconcile_non_literal_domain_name_is_underivable(tmp_path: Path) -> None:
    _make_project(
        tmp_path,
        domain_py=(
            "from protean.domain import Domain\n\n"
            'NAME = "computed"\n'
            "myproj = Domain(name=NAME)\n"
        ),
    )

    manifest = reconcile_manifest(tmp_path)

    assert manifest.domain_name is None
    assert manifest.package_name == "myproj"


def test_reconcile_raises_when_no_composition_root(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()

    with pytest.raises(ValueError, match="No composition root"):
        reconcile_manifest(tmp_path)


def test_reconcile_raises_when_two_composition_roots(tmp_path: Path) -> None:
    _make_project(tmp_path, package="one", domain="one")
    second = tmp_path / "src" / "two"
    second.mkdir()
    (second / "domain.py").write_text(
        DOMAIN_PY_TEMPLATE.format(package="two", domain="two"), encoding="utf-8"
    )

    with pytest.raises(ValueError, match="Ambiguous composition root"):
        reconcile_manifest(tmp_path)


def test_reconcile_derives_domain_name_from_attribute_call(tmp_path: Path) -> None:
    _make_project(
        tmp_path,
        domain_py='import protean\n\nmyproj = protean.Domain(name="Attributed")\n',
    )

    assert reconcile_manifest(tmp_path).domain_name == "Attributed"


def test_reconcile_skips_calls_that_are_not_domain(tmp_path: Path) -> None:
    _make_project(
        tmp_path,
        domain_py=(
            "from protean.domain import Domain\n\n"
            'print("booting")\n'
            'myproj = Domain(name="Skipped")\n'
        ),
    )

    assert reconcile_manifest(tmp_path).domain_name == "Skipped"


def test_reconcile_ignores_domain_call_on_computed_callable(tmp_path: Path) -> None:
    # The callable is a subscript, neither a Name nor an Attribute node, so no domain
    # name derives from it.
    _make_project(
        tmp_path,
        domain_py=(
            "from protean.domain import Domain\n\n"
            "builders = [Domain]\n"
            'myproj = builders[0](name="Computed")\n'
        ),
    )

    manifest = reconcile_manifest(tmp_path)

    assert manifest.domain_name is None
    assert manifest.package_name == "myproj"


def test_reconcile_skips_domain_keyword_that_is_not_name(tmp_path: Path) -> None:
    _make_project(
        tmp_path,
        domain_py=(
            "from protean.domain import Domain\n\n"
            'myproj = Domain(identity_type="uuid", name="Named")\n'
        ),
    )

    assert reconcile_manifest(tmp_path).domain_name == "Named"


def test_reconcile_ignores_domain_call_nested_in_a_function(tmp_path: Path) -> None:
    # A ``Domain(name=...)`` inside a factory function is not the composition root.
    _make_project(
        tmp_path,
        domain_py=(
            "from protean.domain import Domain\n\n"
            "def build():\n"
            '    return Domain(name="Nested")\n\n'
            "myproj = build()\n"
        ),
    )

    manifest = reconcile_manifest(tmp_path)

    assert manifest.domain_name is None
    assert manifest.package_name == "myproj"


def test_reconcile_prefers_module_level_domain_over_nested_one(tmp_path: Path) -> None:
    _make_project(
        tmp_path,
        domain_py=(
            "from protean.domain import Domain\n\n"
            "class Factory:\n"
            '    fallback = Domain(name="Nested")\n\n'
            'myproj = Domain(name="Real")\n'
        ),
    )

    assert reconcile_manifest(tmp_path).domain_name == "Real"


def test_reconcile_takes_the_first_of_two_module_level_domains(tmp_path: Path) -> None:
    # The first assignment in the source wins, whatever the AST traversal order.
    _make_project(
        tmp_path,
        domain_py=(
            "from protean.domain import Domain\n\n"
            'myproj = Domain(name="First")\n'
            'other = Domain(name="Second")\n'
        ),
    )

    assert reconcile_manifest(tmp_path).domain_name == "First"


def test_reconcile_derives_domain_name_from_annotated_assignment(
    tmp_path: Path,
) -> None:
    _make_project(
        tmp_path,
        domain_py=(
            "from protean.domain import Domain\n\n"
            'myproj: Domain = Domain(name="Annotated")\n'
        ),
    )

    assert reconcile_manifest(tmp_path).domain_name == "Annotated"


def test_reconcile_domain_name_underivable_on_syntax_error(tmp_path: Path) -> None:
    _make_project(
        tmp_path,
        domain_py="from protean.domain import Domain\n\nmyproj = Domain(name=\n",
    )

    manifest = reconcile_manifest(tmp_path)

    assert manifest.domain_name is None
    assert manifest.package_name == "myproj"


def test_reconcile_domain_name_underivable_on_non_utf8_file(tmp_path: Path) -> None:
    """Non-UTF-8 source leaves the domain name unknown without stopping manifest operations (#2668)."""
    _make_project(tmp_path, package="shop", domain="shop")
    domain_file = tmp_path / "src" / "shop" / "domain.py"
    source = 'from protean import Domain\n\n# Café\ndomain = Domain(name="shop")\n'
    domain_file.write_bytes(source.encode("latin-1"))

    with pytest.raises(UnicodeDecodeError):
        domain_file.read_text(encoding="utf-8")

    manifest = reconcile_manifest(tmp_path)

    assert manifest.domain_name is None
    assert manifest.package_name == "shop"

    manifest_path = write_manifest(tmp_path)

    assert manifest_path == (tmp_path / ".protean" / "project.json").resolve()
    assert json.loads(manifest_path.read_text(encoding="utf-8"))["domain_name"] is None

    drift = check_manifest_drift(tmp_path)

    assert drift.status == ManifestDriftStatus.MATCH
    assert drift.divergences == ()


def test_derive_domain_name_returns_none_for_non_utf8_file(tmp_path: Path) -> None:
    """A Latin-1 composition root yields no domain name (#2668)."""
    domain_file = tmp_path / "domain.py"
    source = 'from protean import Domain\n\n# Café\ndomain = Domain(name="shop")\n'
    domain_file.write_bytes(source.encode("latin-1"))

    assert _derive_domain_name(domain_file) is None


def test_derive_domain_name_returns_none_for_unreadable_file(tmp_path: Path) -> None:
    # A missing file stands in for one that cannot be read.
    assert _derive_domain_name(tmp_path / "nonexistent.py") is None


def test_write_then_load_returns_matching_manifest(tmp_path: Path) -> None:
    _make_project(tmp_path, package="acme", domain="Acme")

    assert not (tmp_path / ".protean").exists()
    path = write_manifest(tmp_path)

    assert path == (tmp_path / ".protean" / "project.json").resolve()
    loaded = load_stored_manifest(tmp_path / ".protean")
    assert loaded is not None
    manifest, loaded_path = loaded
    assert loaded_path == tmp_path / ".protean" / "project.json"
    assert manifest.package_name == "acme"
    assert manifest.domain_name == "Acme"
    assert manifest.layout.composition_root == "src/acme/domain.py"


def test_write_is_sorted_with_trailing_newline(tmp_path: Path) -> None:
    _make_project(tmp_path)

    path = write_manifest(tmp_path)
    content = path.read_text(encoding="utf-8")

    assert content.endswith("\n")
    data = json.loads(content)
    assert content == json.dumps(data, indent=2, sort_keys=True) + "\n"


def test_write_does_not_clobber_existing_protean_siblings(tmp_path: Path) -> None:
    _make_project(tmp_path)
    protean_dir = tmp_path / ".protean"
    protean_dir.mkdir()
    (protean_dir / "config.toml").write_text("keep = true\n", encoding="utf-8")
    (protean_dir / "ir.json").write_text('{"keep": true}\n', encoding="utf-8")

    write_manifest(tmp_path)

    assert (protean_dir / "config.toml").read_text(encoding="utf-8") == "keep = true\n"
    assert (protean_dir / "ir.json").read_text(encoding="utf-8") == '{"keep": true}\n'


def test_manifest_dict_round_trips(tmp_path: Path) -> None:
    _make_project(tmp_path, package="acme", domain="Acme")
    manifest = reconcile_manifest(tmp_path)

    assert ProjectManifest.from_dict(manifest.to_dict()) == manifest


def test_manifest_dict_round_trips_with_none_domain(tmp_path: Path) -> None:
    manifest = ProjectManifest(
        manifest_version=MANIFEST_VERSION,
        package_name="acme",
        domain_name=None,
        layout=ProjectLayout(
            composition_root="src/acme/domain.py",
            config_file="src/acme/domain.toml",
            tests_dir="tests",
        ),
    )

    assert ProjectManifest.from_dict(manifest.to_dict()) == manifest


def test_load_stored_manifest_missing_returns_none(tmp_path: Path) -> None:
    (tmp_path / ".protean").mkdir()

    assert load_stored_manifest(tmp_path / ".protean") is None


def test_load_stored_manifest_invalid_json_raises(tmp_path: Path) -> None:
    protean_dir = tmp_path / ".protean"
    protean_dir.mkdir()
    (protean_dir / "project.json").write_text("{not json", encoding="utf-8")

    with pytest.raises(ValueError, match="Invalid JSON"):
        load_stored_manifest(protean_dir)


def test_load_stored_manifest_unreadable_raises(tmp_path: Path) -> None:
    protean_dir = tmp_path / ".protean"
    protean_dir.mkdir()
    # A directory at the path exists, and reading it raises OSError.
    (protean_dir / "project.json").mkdir()

    with pytest.raises(ValueError, match="Could not read"):
        load_stored_manifest(protean_dir)


def test_load_stored_manifest_malformed_shape_raises(tmp_path: Path) -> None:
    protean_dir = tmp_path / ".protean"
    protean_dir.mkdir()
    (protean_dir / "project.json").write_text(
        json.dumps({"manifest_version": "1.0"}), encoding="utf-8"
    )

    with pytest.raises(ValueError, match="Malformed manifest"):
        load_stored_manifest(protean_dir)


def _valid_manifest_dict() -> dict:
    return {
        "manifest_version": "1.0",
        "package_name": "acme",
        "domain_name": "Acme",
        "layout": {
            "composition_root": "src/acme/domain.py",
            "config_file": "src/acme/domain.toml",
            "tests_dir": "tests",
        },
    }


def test_manifest_from_dict_rejects_non_mapping_payload() -> None:
    with pytest.raises(ValueError, match="must be a mapping"):
        ProjectManifest.from_dict(["not", "a", "mapping"])  # type: ignore[arg-type]


def test_manifest_from_dict_rejects_non_string_field() -> None:
    # ``from_dict`` must not coerce the number ``1.0`` to the string ``"1.0"``.
    data = _valid_manifest_dict()
    data["manifest_version"] = 1.0

    with pytest.raises(ValueError, match="'manifest_version' must be a string"):
        ProjectManifest.from_dict(data)


def test_manifest_from_dict_rejects_non_string_domain_name() -> None:
    data = _valid_manifest_dict()
    data["domain_name"] = 123

    with pytest.raises(ValueError, match="'domain_name' must be a string or null"):
        ProjectManifest.from_dict(data)


def test_manifest_from_dict_rejects_missing_layout() -> None:
    data = _valid_manifest_dict()
    del data["layout"]

    with pytest.raises(ValueError, match="missing required field 'layout'"):
        ProjectManifest.from_dict(data)


def test_layout_from_dict_rejects_missing_field() -> None:
    with pytest.raises(ValueError, match="missing required field 'tests_dir'"):
        ProjectLayout.from_dict({"composition_root": "x", "config_file": "y"})


def test_layout_from_dict_rejects_non_object() -> None:
    with pytest.raises(ValueError, match="'layout' must be an object"):
        ProjectLayout.from_dict("not-an-object")  # type: ignore[arg-type]


def test_layout_from_dict_rejects_non_string_field() -> None:
    with pytest.raises(ValueError, match="'composition_root' must be a string"):
        ProjectLayout.from_dict(
            {"composition_root": 1, "config_file": "x", "tests_dir": "tests"}
        )


def test_load_stored_manifest_wrong_typed_field_raises(tmp_path: Path) -> None:
    protean_dir = tmp_path / ".protean"
    protean_dir.mkdir()
    data = _valid_manifest_dict()
    data["package_name"] = 42
    (protean_dir / "project.json").write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValueError, match="Malformed manifest"):
        load_stored_manifest(protean_dir)


def test_drift_reports_match_for_a_fresh_manifest(tmp_path: Path) -> None:
    _make_project(tmp_path)
    write_manifest(tmp_path)

    result = check_manifest_drift(tmp_path)

    assert result.status == ManifestDriftStatus.MATCH
    assert result.divergences == ()
    assert result.manifest_file == (tmp_path / ".protean" / "project.json").resolve()


def test_drift_reports_no_manifest_when_absent(tmp_path: Path) -> None:
    _make_project(tmp_path)

    result = check_manifest_drift(tmp_path)

    assert result.status == ManifestDriftStatus.NO_MANIFEST
    assert result.divergences == ()
    assert result.manifest_file is None


def test_drift_on_renamed_package_directory_changes_nothing(tmp_path: Path) -> None:
    _make_project(tmp_path, package="myproj", domain="myproj")
    manifest_path = write_manifest(tmp_path)
    before = manifest_path.read_bytes()

    (tmp_path / "src" / "myproj").rename(tmp_path / "src" / "renamed")

    result = check_manifest_drift(tmp_path)

    assert result.status == ManifestDriftStatus.DRIFTED
    drifted_fields = {d.field for d in result.divergences}
    assert "package_name" in drifted_fields
    assert "layout.composition_root" in drifted_fields
    assert "layout.config_file" in drifted_fields
    # The moved ``domain.py`` still holds ``name="myproj"``.
    assert "domain_name" not in drifted_fields
    assert manifest_path.read_bytes() == before


def test_hand_edited_manifest_reads_as_drift_and_disk_wins(tmp_path: Path) -> None:
    _make_project(tmp_path, package="myproj", domain="myproj")
    manifest_path = write_manifest(tmp_path)

    tampered = json.loads(manifest_path.read_text(encoding="utf-8"))
    tampered["manifest_version"] = "0.9"
    tampered["package_name"] = "hacked"
    tampered["domain_name"] = "Hacked"
    tampered["layout"]["composition_root"] = "src/hacked/domain.py"
    manifest_path.write_text(
        json.dumps(tampered, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    before = manifest_path.read_bytes()

    result = check_manifest_drift(tmp_path)

    assert result.status == ManifestDriftStatus.DRIFTED
    by_field = {d.field: d for d in result.divergences}
    assert by_field["manifest_version"].stored == "0.9"
    assert by_field["manifest_version"].recomputed == MANIFEST_VERSION
    assert by_field["package_name"].stored == "hacked"
    assert by_field["package_name"].recomputed == "myproj"
    assert by_field["domain_name"].stored == "Hacked"
    assert by_field["domain_name"].recomputed == "myproj"
    assert by_field["layout.composition_root"].recomputed == "src/myproj/domain.py"
    assert manifest_path.read_bytes() == before


def test_stale_manifest_version_alone_reads_as_drift(tmp_path: Path) -> None:
    _make_project(tmp_path, package="myproj", domain="myproj")
    manifest_path = write_manifest(tmp_path)

    tampered = json.loads(manifest_path.read_text(encoding="utf-8"))
    tampered["manifest_version"] = "0.9"
    manifest_path.write_text(
        json.dumps(tampered, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    result = check_manifest_drift(tmp_path)

    assert result.status == ManifestDriftStatus.DRIFTED
    assert [d.field for d in result.divergences] == ["manifest_version"]
    assert result.divergences[0].stored == "0.9"
    assert result.divergences[0].recomputed == MANIFEST_VERSION


def test_non_literal_domain_name_reads_as_drift_against_stored_literal(
    tmp_path: Path,
) -> None:
    _make_project(tmp_path, package="myproj", domain="myproj")
    manifest_path = write_manifest(tmp_path)

    (tmp_path / "src" / "myproj" / "domain.py").write_text(
        "from protean.domain import Domain\n\n"
        'NAME = "myproj"\n'
        "myproj = Domain(name=NAME)\n",
        encoding="utf-8",
    )

    result = check_manifest_drift(tmp_path)

    assert result.status == ManifestDriftStatus.DRIFTED
    by_field = {d.field: d for d in result.divergences}
    assert by_field["domain_name"].stored == "myproj"
    assert by_field["domain_name"].recomputed is None
    assert manifest_path.exists()


def test_protean_new_writes_a_loadable_manifest() -> None:
    with isolated_filesystem() as project_dir:
        result = runner.invoke(
            app,
            [
                "new",
                "foobar",
                "-o",
                project_dir,
                "--defaults",
                "--skip-setup",
                "-d",
                "author_name=John Doe",
                "-d",
                "author_email=john@doe.com",
            ],
        )

        assert result.exit_code == 0, result.output
        manifest_file = Path(project_dir) / "foobar" / ".protean" / "project.json"
        assert manifest_file.is_file()
        loaded = load_stored_manifest(manifest_file.parent)
        assert loaded is not None
        manifest, _ = loaded
        assert manifest.package_name == "foobar"
        assert manifest.layout.composition_root == "src/foobar/domain.py"


def test_protean_new_dry_run_writes_no_manifest() -> None:
    with isolated_filesystem() as project_dir:
        result = runner.invoke(
            app,
            [
                "new",
                "foobar",
                "-o",
                project_dir,
                "--dry-run",
                "--defaults",
                "-d",
                "author_name=John Doe",
                "-d",
                "author_email=john@doe.com",
            ],
        )

        assert result.exit_code == 0, result.output
        assert not (Path(project_dir) / "foobar").exists()
