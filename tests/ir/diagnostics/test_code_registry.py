import ast
import hashlib
import sys
import tomllib
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

import protean
from protean.dx import pack
from protean.ir.diagnostics import (
    REGISTRY,
    CodeMeta,
    Diagnostic,
    DiagnosticCode,
    ResolvingOperation,
    _teaching_skills_for,
    build_diagnostic,
    resolve,
)

# Add a new category to this set in the same commit. The metadata test then
# fails on a misspelt category such as "bounded_contex".
ALLOWED_CATEGORIES = frozenset(
    {
        "aggregate_design",
        "bounded_context",
        "configuration",
        "deprecation",
        "handler_completeness",
        "invariants",
        "naming_conventions",
        "persistence",
        "unsupported",
        "usage",
        "versioning",
    }
)

# The schema's diagnostic ``level`` enum (schema.json).
ALLOWED_LEVELS = frozenset({"error", "warning", "info"})

# A code reaches a user as a static ``protean check`` rule (``lint``), on an
# exception raised at init or run time (``raise``), or from the staleness check
# (``staleness``).
ALLOWED_KINDS = frozenset({"lint", "raise", "staleness"})

# The producer files, relative to the source root. ``ir/staleness.py``
# references the ``kind="staleness"`` code. ``domain/__init__.py``,
# ``domain/config.py`` and the ``core/`` files reference the ``kind="raise"``
# codes. The other producer files reference the ``kind="lint"`` rules.
PRODUCER_FILES = (
    "ir/builder.py",
    "domain/validation.py",
    "domain/__init__.py",
    "domain/config.py",
    "core/entity.py",
    "core/repository.py",
    "core/value_object.py",
    "ir/staleness.py",
    "_deprecation.py",
)


def _src_root() -> Path:
    return Path(protean.__file__).parent


def _referenced_codes() -> set[str]:
    """Return every ``DiagnosticCode.<NAME>`` that the producer files reference."""
    referenced: set[str] = set()
    root = _src_root()
    for rel in PRODUCER_FILES:
        tree = ast.parse((root / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "DiagnosticCode"
            ):
                referenced.add(node.attr)
    return referenced


class TestRegistryCompleteness:
    def test_registry_covers_exactly_the_enum(self):
        assert set(REGISTRY) == set(DiagnosticCode)

    def test_every_code_has_wellformed_metadata(self):
        assert len(REGISTRY) > 0
        for code, meta in REGISTRY.items():
            assert isinstance(meta, CodeMeta), code
            assert meta.category in ALLOWED_CATEGORIES, (code, meta.category)
            assert meta.level in ALLOWED_LEVELS, (code, meta.level)
            assert meta.kind in ALLOWED_KINDS, (code, meta.kind)
            assert meta.meaning.strip(), f"{code} has an empty meaning"
            assert meta.rationale.strip(), f"{code} has an empty rationale"
            assert meta.fix.strip(), f"{code} has an empty fix"

    def test_registry_matches_codes_the_producers_reference(self):
        referenced = _referenced_codes()
        registry_names = {code.name for code in REGISTRY}
        assert referenced == registry_names, {
            "referenced_but_unregistered": sorted(referenced - registry_names),
            "registered_but_unreferenced": sorted(registry_names - referenced),
        }


class TestGoldenSnapshot:
    # A code is a stable public identifier. Renaming or removing one breaks
    # callers who match on it, such as CI gates, SARIF consumers and suppression
    # lists. Update this snapshot only as a reviewed breaking change, in the same
    # PR as the rename or removal, and never to make a failing test pass.
    EXPECTED_CODES = frozenset(
        {
            "ADAPTER_CALL_IN_DOMAIN",
            "AGGREGATE_NOT_NOUN",
            "AGGREGATE_NO_INVARIANTS",
            "AGGREGATE_TOO_LARGE",
            "AGGREGATE_WITHOUT_COMMAND_HANDLER",
            "CIRCULAR_CLUSTER_DEPENDENCY",
            "COMMAND_HANDLER_CROSS_CLUSTER",
            "COMMAND_NOT_IMPERATIVE",
            "CONFIG_AMBIGUOUS_ELEMENT_NAME",
            "CONFIG_ELEMENT_NOT_REGISTERED",
            "CONFIG_EVENT_STORE_NOT_INITIALIZED",
            "CONFIG_INVALID_FIELD_DEFAULTS",
            "CONFIG_UNRESOLVED_ENV_VAR",
            "CROSS_AGGREGATE_REFERENCE",
            "DEPRECATED_ELEMENT",
            "DEPRECATED_FIELD",
            "ENUM_COMPARED_WITH_RAW_VALUE",
            "ES_AGGREGATE_NO_EVENTS",
            "ES_APPEND_MIXED_WITH_DATABASE_WRITE",
            "ES_EVENT_MISSING_APPLY",
            "ES_STATE_CHANGED_OUTSIDE_APPLY",
            "EVENT_HANDLER_FOREIGN_EVENT",
            "EVENT_NOT_PAST_TENSE",
            "EVENT_WITHOUT_DATA",
            "HANDLER_PERSISTS_AND_CALLS_OUT",
            "HANDLER_TOO_BROAD",
            "INFRA_IMPORT_IN_DOMAIN",
            "INVARIANT_POST_FAILED",
            "INVARIANT_PRE_FAILED",
            "IR_STALE",
            "LOW_POOL_SIZE",
            "PLAIN_ALIAS_FIELD_TYPE",
            "POST_INIT_NEVER_CALLED",
            "PROCESS_MANAGER_UNCLOSED",
            "PROJECTION_WITHOUT_PROJECTOR",
            "PROJECTOR_HANDLES_ORPHANED_EVENT",
            "PUBLISHED_NO_EXTERNAL_BROKER",
            "QUERY_HANDLER_WITHOUT_QUERY",
            "SUBSCRIBER_NO_STREAMS",
            "UNBOUNDED_INDEXED_STRING",
            "UNHANDLED_EVENT",
            "UNINDEXED_FILTER_PATH",
            "UNRAISED_EVENT",
            "UNSOURCED_PROJECTION_FIELD",
            "UNSUPPORTED_ELEMENT_CLASS",
            "UNUSED_COMMAND",
            "UPCASTER_GAP",
            "USAGE_CACHE_BACKED_NO_REPOSITORY",
            "USAGE_DUPLICATE_DATABASE_MODEL",
            "USAGE_ELEMENT_NOT_REGISTERED",
            "USAGE_ENRICHER_NOT_CALLABLE",
            "USAGE_NOT_A_PROJECTION",
            "USAGE_REPOSITORY_ON_EVENT_SOURCED_AGGREGATE",
            "USAGE_UNKNOWN_ELEMENT_TYPE",
            "VALUE_OBJECT_ENTITY_MISMATCH",
            "VALUE_OBJECT_INVARIANT_FAILED",
        }
    )

    # The codes carried on init or run-time exceptions (``kind="raise"``). The
    # metadata digest below leaves out ``kind``, so this set freezes the
    # lint/raise split on its own. This test fails when a code moves between the
    # two kinds. The move changes whether the check catalog documents the
    # code.
    EXPECTED_RAISE_CODES = frozenset(
        {
            "CONFIG_AMBIGUOUS_ELEMENT_NAME",
            "CONFIG_ELEMENT_NOT_REGISTERED",
            "CONFIG_EVENT_STORE_NOT_INITIALIZED",
            "CONFIG_INVALID_FIELD_DEFAULTS",
            "CONFIG_UNRESOLVED_ENV_VAR",
            "INVARIANT_POST_FAILED",
            "INVARIANT_PRE_FAILED",
            "UNSUPPORTED_ELEMENT_CLASS",
            "USAGE_CACHE_BACKED_NO_REPOSITORY",
            "USAGE_DUPLICATE_DATABASE_MODEL",
            "USAGE_ELEMENT_NOT_REGISTERED",
            "USAGE_ENRICHER_NOT_CALLABLE",
            "USAGE_NOT_A_PROJECTION",
            "USAGE_REPOSITORY_ON_EVENT_SOURCED_AGGREGATE",
            "USAGE_UNKNOWN_ELEMENT_TYPE",
            "VALUE_OBJECT_INVARIANT_FAILED",
        }
    )

    def test_code_set_is_frozen(self):
        actual = {code.value for code in DiagnosticCode}
        assert actual == self.EXPECTED_CODES, {
            "added (breaking if a rename)": sorted(actual - self.EXPECTED_CODES),
            "removed (breaking)": sorted(self.EXPECTED_CODES - actual),
        }

    def test_raise_kind_split_is_frozen(self):
        actual = {c.value for c, meta in REGISTRY.items() if meta.kind == "raise"}
        assert actual == self.EXPECTED_RAISE_CODES, {
            "newly raise (or wrongly flipped)": sorted(
                actual - self.EXPECTED_RAISE_CODES
            ),
            "no longer raise": sorted(self.EXPECTED_RAISE_CODES - actual),
        }

    # The codes that staleness_diagnostic produces (``kind="staleness"``). This
    # set freezes them on their own, so a code added to or moved into this kind
    # is a reviewed change.
    EXPECTED_STALENESS_CODES = frozenset({"IR_STALE"})

    def test_staleness_kind_split_is_frozen(self):
        actual = {c.value for c, meta in REGISTRY.items() if meta.kind == "staleness"}
        assert actual == self.EXPECTED_STALENESS_CODES, {
            "newly staleness": sorted(actual - self.EXPECTED_STALENESS_CODES),
            "no longer staleness": sorted(self.EXPECTED_STALENESS_CODES - actual),
        }

    # This map pairs each code that has a resolving operation with its exact
    # command. A code appears here only where a real command clears the
    # failure. Freezing the map makes a new pairing, or a changed command or
    # argument, a reviewed change.
    EXPECTED_RESOLUTIONS = {
        "IR_STALE": ("protean-check-staleness", ("--fix",)),
    }

    def test_resolution_map_is_frozen(self):
        actual = {
            code.value: (meta.resolution.command, meta.resolution.args)
            for code, meta in REGISTRY.items()
            if meta.resolution is not None
        }
        assert actual == self.EXPECTED_RESOLUTIONS, {
            "added or changed": {
                k: v for k, v in actual.items() if self.EXPECTED_RESOLUTIONS.get(k) != v
            },
            "removed": sorted(set(self.EXPECTED_RESOLUTIONS) - set(actual)),
        }


def _meta_digest(meta: CodeMeta) -> str:
    canon = f"{meta.category}␟{meta.level}␟{meta.meaning}␟{meta.rationale}␟{meta.fix}"
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]


class TestMetadataSnapshot:
    # The code-set snapshot freezes the identifiers. These per-code digests
    # freeze the metadata text of each code. Users read the rationale and fix on
    # the IR, SARIF and check output, so a change of wording fails the build even
    # when the string stays non-empty.
    #
    # When this test fails for an intended change, regenerate the digest of each
    # affected code in the same commit as the edit. The reviewer then sees the
    # digest change beside the text change. Never refresh every digest to make the
    # test pass.
    EXPECTED_DIGESTS = {
        "ADAPTER_CALL_IN_DOMAIN": "b709063b030e4922",
        "AGGREGATE_NOT_NOUN": "9b8de4a5ad83aec8",
        "AGGREGATE_NO_INVARIANTS": "dcd39a6b24d9fb7b",
        "AGGREGATE_TOO_LARGE": "1cfc039ec20879c6",
        "AGGREGATE_WITHOUT_COMMAND_HANDLER": "0157c71fcd0bcff6",
        "CIRCULAR_CLUSTER_DEPENDENCY": "88531b85d6e29964",
        "COMMAND_HANDLER_CROSS_CLUSTER": "4f576d68764bd53c",
        "COMMAND_NOT_IMPERATIVE": "065598763d66fd34",
        "CONFIG_AMBIGUOUS_ELEMENT_NAME": "f755827986c14e45",
        "CONFIG_ELEMENT_NOT_REGISTERED": "eb3cd52052ab9f28",
        "CONFIG_EVENT_STORE_NOT_INITIALIZED": "c836c803ad0225f1",
        "CONFIG_INVALID_FIELD_DEFAULTS": "c8c416d9a8395327",
        "CONFIG_UNRESOLVED_ENV_VAR": "de62569dadbc3090",
        "CROSS_AGGREGATE_REFERENCE": "eea54017d7b6b604",
        "DEPRECATED_ELEMENT": "5ae99f3b24d74d4b",
        "DEPRECATED_FIELD": "7b5e6dc69ce1d2e6",
        "ENUM_COMPARED_WITH_RAW_VALUE": "c35a9c3cb0791e1b",
        "ES_AGGREGATE_NO_EVENTS": "83f1637cf49c5525",
        "ES_APPEND_MIXED_WITH_DATABASE_WRITE": "364163d39c47b633",
        "ES_EVENT_MISSING_APPLY": "2a7aee9d22c8974d",
        "ES_STATE_CHANGED_OUTSIDE_APPLY": "b0ae2cd47046e907",
        "EVENT_HANDLER_FOREIGN_EVENT": "a691537144dd1fff",
        "EVENT_NOT_PAST_TENSE": "991ca4dd80370014",
        "EVENT_WITHOUT_DATA": "75f2114e226c119f",
        "HANDLER_PERSISTS_AND_CALLS_OUT": "d29fa9ba2979ec15",
        "HANDLER_TOO_BROAD": "13aca3a2584e4377",
        "INFRA_IMPORT_IN_DOMAIN": "e9473616069280ed",
        "INVARIANT_POST_FAILED": "37d992e3004d697b",
        "INVARIANT_PRE_FAILED": "f6483dfa9d342897",
        "IR_STALE": "773e8d3ab35252da",
        "LOW_POOL_SIZE": "e709be40fa308c30",
        "PLAIN_ALIAS_FIELD_TYPE": "9de6f333494739c6",
        "POST_INIT_NEVER_CALLED": "85e64cd2c0b9e718",
        "PROCESS_MANAGER_UNCLOSED": "047584f91a3ef45f",
        "PROJECTION_WITHOUT_PROJECTOR": "a0e32732676a7838",
        "PROJECTOR_HANDLES_ORPHANED_EVENT": "eb2d245c2234e661",
        "PUBLISHED_NO_EXTERNAL_BROKER": "728d44e069135f88",
        "QUERY_HANDLER_WITHOUT_QUERY": "69fca93d3ffe5f1b",
        "SUBSCRIBER_NO_STREAMS": "30f85527c0e2d4c7",
        "UNBOUNDED_INDEXED_STRING": "5436e554f137a2ba",
        "UNHANDLED_EVENT": "27be7a540757fc9e",
        "UNINDEXED_FILTER_PATH": "9addf817d45187a5",
        "UNRAISED_EVENT": "f61f2645ce7ebe2a",
        "UNSOURCED_PROJECTION_FIELD": "4b998d8bc664920f",
        "UNSUPPORTED_ELEMENT_CLASS": "8e29c9598a8468e5",
        "UNUSED_COMMAND": "8783ef193a40845a",
        "UPCASTER_GAP": "000698e8cb76386a",
        "USAGE_CACHE_BACKED_NO_REPOSITORY": "95b3e4a196988166",
        "USAGE_DUPLICATE_DATABASE_MODEL": "88a73bad6dba0529",
        "USAGE_ELEMENT_NOT_REGISTERED": "fe67d5e110e4bbac",
        "USAGE_ENRICHER_NOT_CALLABLE": "5c96e4c23003e66c",
        "USAGE_NOT_A_PROJECTION": "854b5708a5ec40a5",
        "USAGE_REPOSITORY_ON_EVENT_SOURCED_AGGREGATE": "7fd7b2cc33e15ce9",
        "USAGE_UNKNOWN_ELEMENT_TYPE": "840400ec794f376d",
        "VALUE_OBJECT_ENTITY_MISMATCH": "cadc206edc50697c",
        "VALUE_OBJECT_INVARIANT_FAILED": "147df7e5751ce7c2",
    }

    def test_metadata_text_is_frozen(self):
        actual = {code.value: _meta_digest(meta) for code, meta in REGISTRY.items()}
        drifted = {
            code: (self.EXPECTED_DIGESTS.get(code), digest)
            for code, digest in actual.items()
            if self.EXPECTED_DIGESTS.get(code) != digest
        }
        assert not drifted, {"code: (expected, actual)": drifted}

    def test_snapshot_has_an_entry_per_code(self):
        # This catches a new code with no frozen digest, and a digest left behind
        # for a removed code.
        assert set(self.EXPECTED_DIGESTS) == {code.value for code in DiagnosticCode}

    def test_digest_detects_a_text_change(self):
        # A digest that hashed to a constant would let test_metadata_text_is_frozen
        # pass on any text.
        code = DiagnosticCode.AGGREGATE_TOO_LARGE
        meta = REGISTRY[code]
        tweaked = CodeMeta(
            category=meta.category,
            level=meta.level,
            meaning=meta.meaning,
            rationale=meta.rationale,
            fix=meta.fix + " (edited)",
        )
        assert _meta_digest(tweaked) != _meta_digest(meta)


class TestAggregateTooLargeText:
    def test_meaning_describes_an_entity_count(self):
        # The builder counts the entities in the aggregate's cluster, so the
        # text must say entities and must not say fields.
        meaning = REGISTRY[DiagnosticCode.AGGREGATE_TOO_LARGE].meaning
        assert "entities" in meaning
        assert "field" not in meaning.lower()


class TestResolve:
    def test_resolve_returns_registry_metadata(self):
        for code in DiagnosticCode:
            assert resolve(code) is REGISTRY[code]

    def test_warnings_channel_code_resolves_rationale_and_fix(self):
        # LOW_POOL_SIZE is emitted only on the thin ``_warnings`` channel, which
        # carries the code and context and no rule block. A lookup must still
        # find its rationale and fix, so that the "every diagnostic names its
        # fix" contract holds for it.
        meta = resolve(DiagnosticCode.LOW_POOL_SIZE)
        assert meta.rationale.strip()
        assert meta.fix.strip()


class TestBuildDiagnostic:
    def test_resolves_defaults_from_registry(self):
        code = DiagnosticCode.AGGREGATE_TOO_LARGE
        meta = REGISTRY[code]
        d = build_diagnostic(code, element="app.Order", message="too big")

        assert d["code"] == "AGGREGATE_TOO_LARGE"
        # DiagnosticCode is a str subclass, so only an exact type check detects an
        # enum member on the wire.
        assert type(d["code"]) is str
        assert d["category"] == meta.category
        assert d["level"] == meta.level
        assert d["element"] == "app.Order"
        assert d["message"] == "too big"
        assert d["rule"] == {"rationale": meta.rationale, "fix": meta.fix}
        assert d["suggestion"] == meta.fix
        assert "field" not in d

    def test_field_included_only_when_given(self):
        code = DiagnosticCode.DEPRECATED_FIELD
        without = build_diagnostic(code, element="app.Order", message="m")
        assert "field" not in without

        withf = build_diagnostic(code, element="app.Order", message="m", field="tags")
        assert withf["field"] == "tags"

    def test_overrides_win_over_registry(self):
        code = DiagnosticCode.DEPRECATED_FIELD
        d = build_diagnostic(
            code,
            element="app.Order",
            message="m",
            level="warning",
            rationale="site rationale",
            fix="site fix",
        )
        assert d["level"] == "warning"
        assert d["rule"] == {"rationale": "site rationale", "fix": "site fix"}
        # ``suggestion`` defaults to the overridden fix.
        assert d["suggestion"] == "site fix"

    def test_suggestion_override_is_independent_of_fix(self):
        d = build_diagnostic(
            DiagnosticCode.UNBOUNDED_INDEXED_STRING,
            element="app.Order",
            message="m",
            suggestion="name: str = field(max_length=255)",
        )
        assert d["suggestion"] == "name: str = field(max_length=255)"
        assert d["rule"]["fix"] == REGISTRY[DiagnosticCode.UNBOUNDED_INDEXED_STRING].fix

    def test_return_shape_matches_typed_diagnostic_keys(self):
        d = build_diagnostic(
            DiagnosticCode.UNHANDLED_EVENT, element="app.Thing", message="m"
        )
        # ``build_diagnostic`` attaches the optional ``teaching_skills`` once a
        # DX-pack skill declares this code. An equality check against the
        # required keys would then fail.
        assert set(Diagnostic.__required_keys__) <= set(d)
        assert set(d) <= set(Diagnostic.__required_keys__) | set(
            Diagnostic.__optional_keys__
        )
        assert "field" in Diagnostic.__optional_keys__
        assert "location" in Diagnostic.__optional_keys__
        assert "resolving_operation" in Diagnostic.__optional_keys__
        assert "teaching_skills" in Diagnostic.__optional_keys__

    def test_resolving_operation_attached_from_registry(self):
        d = build_diagnostic(DiagnosticCode.IR_STALE, element="app.domain", message="m")
        assert d["resolving_operation"] == {
            "command": "protean-check-staleness",
            "args": ["--fix"],
            "display": "protean-check-staleness --fix",
        }

    def test_resolving_operation_omitted_when_code_has_no_command(self):
        d = build_diagnostic(
            DiagnosticCode.UNHANDLED_EVENT, element="app.Thing", message="m"
        )
        assert "resolving_operation" not in d

    def test_location_included_only_when_given(self):
        without = build_diagnostic(
            DiagnosticCode.CONFIG_UNRESOLVED_ENV_VAR, element="d", message="m"
        )
        assert "location" not in without

        withloc = build_diagnostic(
            DiagnosticCode.CONFIG_UNRESOLVED_ENV_VAR,
            element="d",
            message="m",
            location="Config2._replace_env_var",
        )
        assert withloc["location"] == "Config2._replace_env_var"


class TestTeachingSkillsFor:
    def test_a_missing_pack_module_yields_no_skills(self, monkeypatch):
        # A ``None`` entry in sys.modules makes the import raise ImportError.
        monkeypatch.setitem(sys.modules, "protean.dx.pack", None)

        assert _teaching_skills_for("AGGREGATE_TOO_LARGE") == []

    def test_an_unexpected_error_in_the_index_reaches_the_caller(self, monkeypatch):
        def _broken():
            raise TypeError("bug in the index")

        monkeypatch.setattr(pack, "diagnostic_code_skills", _broken)

        with pytest.raises(TypeError, match="bug in the index"):
            _teaching_skills_for("AGGREGATE_TOO_LARGE")


class TestResolvingOperation:
    def test_render_joins_command_and_args(self):
        op = ResolvingOperation("protean-check-staleness", ("--fix",))
        assert op.render() == "protean-check-staleness --fix"

    def test_render_with_no_args_is_the_bare_command(self):
        op = ResolvingOperation("protean-check-staleness")
        assert op.render() == "protean-check-staleness"

    def test_as_wire_carries_structure_and_display(self):
        op = ResolvingOperation("protean-check-staleness", ("--fix", "--dir=.protean"))
        assert op.as_wire() == {
            "command": "protean-check-staleness",
            "args": ["--fix", "--dir=.protean"],
            "display": "protean-check-staleness --fix --dir=.protean",
        }

    def test_is_frozen(self):
        op = ResolvingOperation("protean-check-staleness", ("--fix",))
        with pytest.raises(FrozenInstanceError):
            op.command = "other"  # type: ignore[misc]


class TestResolutionCommandsAreReal:
    """The command a diagnostic names must be a declared console script.

    An agent runs a resolving operation's command directly. The registry holds
    the command as a bare string. ``pyproject.toml`` declares the console script
    that runs it. A rename or typo on either side fails here,
    so an agent never gets a "command not found". The docs-code catalogs use the
    same guard in `tests/test_diagnostic_codes_are_documented.py`.
    """

    def _declared_scripts(self) -> set[str]:
        pyproject = Path(__file__).resolve().parents[3] / "pyproject.toml"
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        return set(data["project"]["scripts"])

    def test_there_are_resolution_commands_to_check(self):
        # With an empty resolution map, the next test would pass without
        # asserting on any command.
        commands = {
            m.resolution.command for m in REGISTRY.values() if m.resolution is not None
        }
        assert commands

    def test_every_resolution_command_is_a_declared_console_script(self):
        scripts = self._declared_scripts()
        missing = {
            m.resolution.command
            for m in REGISTRY.values()
            if m.resolution is not None and m.resolution.command not in scripts
        }
        assert not missing, (
            f"resolution commands not declared in [project.scripts]: "
            f"{sorted(missing)}. Add the console script to pyproject.toml, or fix "
            "the command string in the diagnostics registry so it names a real "
            "command."
        )
