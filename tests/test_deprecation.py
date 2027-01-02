import inspect
import pathlib
import re
import tomllib
import warnings

import pytest

import protean._deprecation
import protean.exceptions
from protean._deprecation import (
    DEPRECATIONS,
    Deprecation,
    ProteanDeprecationWarning,
    RemovedInProtean017Warning,
    RemovedInProtean019Warning,
    RemovedInProtean020Warning,
    RemovedInProtean021Warning,
    RemovedInProtean10Warning,
    _warning_for_removal,
    deprecated,
    external_stacklevel,
    warn_deprecated,
    warn_from_registry,
)


class TestMechanismIsTheSingleDeprecationSource:
    def test_deprecation_warning_referenced_only_in_the_mechanism(self):
        # A suite-wide ``filterwarnings = error::DeprecationWarning`` cannot work.
        # The stdlib ``re.split`` already warns about a positional ``maxsplit`` in
        # ``utils/domain_discovery.py``. The test scans the source instead.
        # The word boundaries keep the ``ProteanDeprecationWarning`` re-export in
        # ``exceptions.py`` from matching.
        bare = re.compile(r"\bDeprecationWarning\b")
        root = pathlib.Path(protean.__file__).parent
        offenders = sorted(
            str(py.relative_to(root))
            for py in root.rglob("*.py")
            if py.name != "_deprecation.py"
            and "template" not in py.parts
            and bare.search(py.read_text(encoding="utf-8"))
        )
        assert offenders == [], (
            "Hand-rolled DeprecationWarning found; route it through "
            "protean._deprecation (warn_deprecated / @deprecated) instead: "
            f"{offenders}"
        )


class TestWarningHierarchy:
    """Per-version classes subclass ``DeprecationWarning``, so the stdlib default filters and ``-W`` apply to them."""

    @pytest.mark.parametrize(
        "cls",
        [
            RemovedInProtean017Warning,
            RemovedInProtean019Warning,
            RemovedInProtean020Warning,
            RemovedInProtean021Warning,
            RemovedInProtean10Warning,
        ],
    )
    def test_subclasses_the_protean_base_and_deprecation_warning(self, cls):
        assert issubclass(cls, ProteanDeprecationWarning)
        assert issubclass(cls, DeprecationWarning)

    def test_base_is_a_deprecation_warning(self):
        assert issubclass(ProteanDeprecationWarning, DeprecationWarning)

    def test_public_category_path_is_the_same_class(self):
        # The documented filter category is
        # `protean.exceptions.ProteanDeprecationWarning`, so
        # `filterwarnings = error::protean.exceptions.ProteanDeprecationWarning`
        # has to catch every per-version subclass.
        assert protean.exceptions.ProteanDeprecationWarning is ProteanDeprecationWarning
        assert issubclass(
            RemovedInProtean017Warning, protean.exceptions.ProteanDeprecationWarning
        )


class TestWarnDeprecated:
    @pytest.mark.parametrize(
        "removal, expected_cls",
        [
            ("0.17.0", RemovedInProtean017Warning),
            ("0.19.0", RemovedInProtean019Warning),
            ("0.20.0", RemovedInProtean020Warning),
            ("0.21.0", RemovedInProtean021Warning),
            ("1.0.0", RemovedInProtean10Warning),
        ],
    )
    def test_removal_version_selects_the_matching_class(self, removal, expected_cls):
        with pytest.warns(expected_cls) as record:
            warn_deprecated("thing", removal=removal)
        assert len(record) == 1
        assert f"Will be removed in v{removal}." in str(record[0].message)

    def test_message_includes_subject_and_alternative(self):
        with pytest.warns(RemovedInProtean017Warning) as record:
            warn_deprecated(
                "--debug",
                removal="0.17.0",
                alternative="Use --log-level DEBUG instead.",
            )
        message = str(record[0].message)
        assert message == (
            "--debug is deprecated. Use --log-level DEBUG instead. "
            "Will be removed in v0.17.0."
        )

    def test_message_omits_alternative_clause_when_not_given(self):
        with pytest.warns(RemovedInProtean017Warning) as record:
            warn_deprecated("--debug", removal="0.17.0")
        assert str(record[0].message) == (
            "--debug is deprecated. Will be removed in v0.17.0."
        )

    def test_stacklevel_attributes_warning_to_the_caller(self):
        # With ``stacklevel=1`` the direct caller is this test's own frame.
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            warn_deprecated("thing", removal="0.17.0", stacklevel=1)
        assert len(caught) == 1
        assert caught[0].filename == __file__

    @pytest.mark.parametrize("removal", ["0.22.0", "0.17", "1.0", "garbage"])
    def test_unknown_removal_version_falls_back_to_base_without_raising(self, removal):
        # A deprecated call must keep working, so an unregistered version falls back
        # to the base class.
        with pytest.warns(ProteanDeprecationWarning) as record:
            warn_deprecated("thing", removal=removal)
        assert record[0].category is ProteanDeprecationWarning
        assert f"Will be removed in v{removal}." in str(record[0].message)

    def test_no_removal_omits_the_removal_clause(self):
        with pytest.warns(ProteanDeprecationWarning) as record:
            warn_deprecated("Event `OrderPlaced`", alternative="Use `NewOne`.")
        assert record[0].category is ProteanDeprecationWarning
        assert str(record[0].message) == (
            "Event `OrderPlaced` is deprecated. Use `NewOne`."
        )
        assert "Will be removed" not in str(record[0].message)


class TestDeprecatedDecorator:
    def test_call_emits_the_warning(self):
        @deprecated(removal="1.0.0", alternative="Use the new thing instead.")
        def old_helper():
            return "value"

        with pytest.warns(RemovedInProtean10Warning) as record:
            result = old_helper()

        assert result == "value"
        assert str(record[0].message) == (
            "old_helper() is deprecated. Use the new thing instead. "
            "Will be removed in v1.0.0."
        )

    def test_arguments_are_forwarded_unchanged(self):
        @deprecated(removal="1.0.0")
        def add(a, b, *, c=0):
            return a + b + c

        with pytest.warns(RemovedInProtean10Warning):
            assert add(1, 2, c=3) == 6

    def test_subject_replaces_the_default_name_in_the_message(self):
        @deprecated(removal="1.0.0", subject="Repository.update()")
        def update():
            return None

        with pytest.warns(RemovedInProtean10Warning) as record:
            update()

        assert str(record[0].message) == (
            "Repository.update() is deprecated. Will be removed in v1.0.0."
        )

    def test_warning_is_attributed_to_the_call_site_not_internals(self):
        # The decorator uses the default ``stacklevel``. A wrong ``+1`` offset would
        # point the warning into the wrapper in ``_deprecation.py``.
        @deprecated(removal="0.17.0")
        def old_helper():
            return None

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            old_helper()

        assert len(caught) == 1
        assert caught[0].filename == __file__

    def test_functools_wraps_preserves_identity(self):
        @deprecated(removal="1.0.0")
        def documented():
            """Original docstring."""

        assert documented.__name__ == "documented"
        assert documented.__doc__ == "Original docstring."
        assert hasattr(documented, "__wrapped__")

    def test_decoration_does_not_warn_until_called(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error", ProteanDeprecationWarning)

            @deprecated(removal="1.0.0")
            def never_called():  # pragma: no cover - body intentionally unused
                return None

            # The error filter turns a warning at decoration into an exception, so
            # reaching this line proves decoration emitted none.
            assert never_called.__name__ == "never_called"

    def test_unknown_removal_version_fails_at_decoration_time(self):
        # The decorator runs at import, so it can raise before any user code runs.
        # ``warn_deprecated`` runs on the live call path and falls back instead.
        with pytest.raises(ValueError, match="No Protean deprecation warning class"):

            @deprecated(removal="9.9.9")
            def _f():  # pragma: no cover - never defined; decoration raises
                return None

    def test_decoration_error_lists_the_known_versions(self):
        with pytest.raises(ValueError) as exc:

            @deprecated(removal="9.9.9")
            def _f():  # pragma: no cover - never defined; decoration raises
                return None

        for known in ("0.17.0", "0.19.0", "0.20.0", "0.21.0", "1.0.0"):
            assert known in str(exc.value)
        assert "0.18.0" not in str(exc.value)

    def test_removed_0_18_warning_class_is_gone(self):
        assert not hasattr(protean._deprecation, "RemovedInProtean018Warning")

    def test_closed_0_18_window_is_no_longer_a_known_version(self):
        with pytest.raises(ValueError, match="No Protean deprecation warning class"):

            @deprecated(removal="0.18.0")
            def _f():  # pragma: no cover - never defined; decoration raises
                return None


_FRAMES = pathlib.Path(__file__).parent / "deprecation_frames"


def _exec_frame_module(file_name: str, namespace: dict) -> None:
    """Run ``deprecation_frames/<file_name>`` in ``namespace``."""
    path = _FRAMES / file_name
    exec(compile(path.read_text(), str(path), "exec"), namespace)


def _module_function(module_name: str, file_name: str, name: str):
    """Build a function whose frame reports ``module_name`` as its module.

    ``external_stacklevel`` decides by the frame's ``__name__`` global, so this
    stands in for a function defined in that module.
    """
    namespace = {"__name__": module_name}
    _exec_frame_module(file_name, namespace)
    return namespace[name]


class TestExternalStacklevel:
    def test_caller_outside_protean_gets_one(self):
        # The test module is ``tests.*``, so the caller is already user code.
        assert external_stacklevel() == 1

    @pytest.mark.parametrize("module_name", ["protean", "protean.core.fake"])
    def test_protean_frames_are_skipped(self, module_name):
        inner = _module_function(module_name, "frame_inner.py", "inner")
        outer = _module_function(module_name, "frame_outer.py", "outer")
        assert inner() == 2
        assert outer(inner) == 3

    @pytest.mark.parametrize("module_name", ["proteanx", "protean_app"])
    def test_lookalike_module_counts_as_user_code(self, module_name):
        inner = _module_function(module_name, "frame_inner.py", "inner")
        assert inner() == 1

    @pytest.mark.parametrize("namespace", [{}, {"__name__": 42}])
    def test_frame_without_a_str_module_name_counts_as_user_code(self, namespace):
        namespace = {**namespace}
        _exec_frame_module("frame_inner.py", namespace)
        assert namespace["inner"]() == 1

    def test_all_protean_stack_points_past_the_top(self, monkeypatch):
        monkeypatch.setattr(
            protean._deprecation, "_is_protean_module", lambda name: True
        )
        frame = inspect.currentframe()
        depth = 0
        while frame is not None:
            depth += 1
            frame = frame.f_back

        assert external_stacklevel() == depth + 1

    def test_warning_lands_on_the_first_line_outside_protean(self):
        warn_site = _module_function(
            "protean.core.fake", "frame_warn_site.py", "warn_site"
        )
        entry = _module_function("protean.domain.fake", "frame_entry.py", "entry")
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            expected_line = inspect.currentframe().f_lineno + 1
            entry(warn_site)

        assert len(caught) == 1
        assert caught[0].category is RemovedInProtean020Warning
        assert caught[0].filename == __file__
        assert caught[0].lineno == expected_line


_REMOVED_IN_0_19 = (
    "is_event_sourced_alias",
    "command_published_option",
    "method_field",
    "nested_field",
    "list_pickled",
    "utils_plumbing",
)
_TO_0_20 = (
    "dao_update",
    "queryset_update",
)
_TO_0_21 = (
    "adapter_conformance_plugin",
    "get_generic_test_dir",
    "test_adapter_marker_capabilities",
    "test_adapter_test_dir",
    "generate_proto_schemas",
    "generate_proto_schema_standalone",
    "enable_outbox_setting",
    "stream_default_turns_on_outbox",
)


class TestRegistryRemovalVersions:
    """A registered deprecation names a planned release, so no entry points at 1.0.0."""

    def test_no_entry_is_scheduled_for_1_0_0(self):
        assert DEPRECATIONS
        assert [s for s, e in DEPRECATIONS.items() if e.removal == "1.0.0"] == []

    def test_the_1_0_class_is_kept_for_existing_filters(self):
        assert _warning_for_removal("1.0.0") is RemovedInProtean10Warning

    @pytest.mark.parametrize(
        "slug, removal, expected_cls",
        [(s, "0.20.0", RemovedInProtean020Warning) for s in _TO_0_20]
        + [(s, "0.21.0", RemovedInProtean021Warning) for s in _TO_0_21],
    )
    def test_entry_warns_with_its_own_version_class(self, slug, removal, expected_cls):
        assert DEPRECATIONS[slug].removal == removal

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            warn_from_registry(slug, "thing")

        assert len(caught) == 1
        assert caught[0].category is expected_cls
        assert f"Will be removed in v{removal}." in str(caught[0].message)

    @pytest.mark.parametrize(
        "slugs, class_name",
        [
            (_TO_0_20, "RemovedInProtean020Warning"),
            (_TO_0_21, "RemovedInProtean021Warning"),
        ],
    )
    def test_runtime_reasons_name_the_class_each_entry_emits(self, slugs, class_name):
        runtime = [s for s in slugs if DEPRECATIONS[s].detection == "runtime"]
        assert runtime
        for slug in runtime:
            assert class_name in (DEPRECATIONS[slug].reason or "")


def _entry(since: str, removal: str) -> Deprecation:
    return Deprecation(
        slug="example",
        name="`example()`",
        since=since,
        removal=removal,
        detection="runtime",
        reason="A call has no static site.",
    )


class TestRemovalFloor:
    """A deprecation warns in at least two minor releases before it is removed."""

    @pytest.mark.parametrize("removal", ["0.19.0", "0.20.0"])
    def test_a_removal_within_two_minors_raises(self, removal):
        with pytest.raises(ValueError, match="earliest removal version is 0.21.0"):
            _entry(since="0.19.0", removal=removal)

    def test_a_removal_two_minors_later_is_accepted(self):
        assert _entry(since="0.19.0", removal="0.21.0").removal == "0.21.0"

    def test_a_removal_in_a_later_major_is_accepted(self):
        assert _entry(since="0.20.0", removal="1.0.0").removal == "1.0.0"

    def test_every_registered_entry_meets_the_floor(self):
        for entry in DEPRECATIONS.values():
            since = tuple(int(p) for p in entry.since.split(".")[:2])
            removal = tuple(int(p) for p in entry.removal.split(".")[:2])
            assert removal >= (since[0], since[1] + 2), entry.slug


class TestRemovedIn019:
    """The APIs deprecated for removal in 0.19.0 are gone, with their registry entries."""

    @pytest.mark.parametrize("slug", _REMOVED_IN_0_19)
    def test_registry_entry_is_removed(self, slug):
        assert DEPRECATIONS
        assert slug not in DEPRECATIONS

    def test_no_entry_is_scheduled_for_0_19_0(self):
        assert DEPRECATIONS
        assert [s for s, e in DEPRECATIONS.items() if e.removal == "0.19.0"] == []

    def test_the_0_19_class_is_kept_for_existing_filters(self):
        assert _warning_for_removal("0.19.0") is RemovedInProtean019Warning

    @pytest.mark.parametrize("name", ["Method", "Nested"])
    def test_serializer_field_import_fails(self, name):
        import protean.fields
        import protean.fields.basic

        assert not hasattr(protean.fields, name)
        assert not hasattr(protean.fields.basic, name)
        with pytest.raises(ImportError):
            exec(f"from protean.fields import {name}", {})
        with pytest.raises(ImportError):
            exec(f"from protean.fields.basic import {name}", {})

    @pytest.mark.parametrize(
        "name",
        [
            "derive_element_class",
            "generate_identity",
            "fully_qualified_name",
            "convert_str_values_to_list",
            "TypeMatcher",
            "utcnow_func",
        ],
    )
    def test_utils_shim_is_gone(self, name):
        import protean.utils

        assert not hasattr(protean.utils, name)
        assert hasattr(protean.utils, f"_{name}")
        with pytest.raises(ImportError):
            exec(f"from protean.utils import {name}", {})

    def test_pytest_config_filters_no_is_event_sourced_warning(self):
        pyproject = pathlib.Path(__file__).resolve().parents[1] / "pyproject.toml"
        config = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        filters = config["tool"]["pytest"]["ini_options"]["filterwarnings"]

        assert filters
        assert not [f for f in filters if "is_event_sourced" in f]
