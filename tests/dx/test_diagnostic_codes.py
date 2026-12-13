from __future__ import annotations

import logging

import pytest

from protean.dx import pack
from protean.ir.diagnostics import REGISTRY, DiagnosticCode, build_diagnostic

# The tests never use a Domain, so they skip the autouse test_domain fixture and
# its setup cost.
pytestmark = pytest.mark.no_test_domain


@pytest.fixture(autouse=True)
def _clear_reverse_index_cache():
    # The reverse index is cached. Clear it around every test so a monkeypatched
    # fake pack never leaks into another test (or out of this file), and the
    # real-pack tests never read a fake index a prior test cached. A test may
    # replace diagnostic_code_skills outright (to make the lookup raise), so
    # clear only when the real cached function is in place.
    def _clear():
        clear = getattr(pack.diagnostic_code_skills, "cache_clear", None)
        if clear is not None:
            clear()

    _clear()
    yield
    _clear()


def _write_skill(root, name: str, body: str) -> None:
    skill_dir = root / pack.SKILLS_DIR / name
    skill_dir.mkdir(parents=True)
    (skill_dir / pack.SKILL_FILE).write_text(body, encoding="utf-8")


# Codes that no skill is required to teach, each with its reason. A skill may
# teach a non-lint exclusion. Several skills do. `check` emits every lint code,
# so a lint exclusion that a skill teaches is stale. The check in
# test_no_lint_exclusion_is_already_taught catches that case.
#
# The set is written by hand, because a non-lint half derived from the enum
# would make test_the_catalog_is_fully_classified pass by construction. A new
# `raise` or `staleness` code would then go unclassified.
#
# A new non-lint code fails test_the_catalog_is_fully_classified until the code
# is named here or made a lint code. A new lint code fails
# test_every_coverable_code_has_a_teaching_skill until a skill teaches it or it
# is named here.
_EXCLUDED_CODES = {
    # kind="raise": Protean raises these at runtime when a domain is
    # misconfigured or an invariant fails, so `check` never emits them.
    "CONFIG_AMBIGUOUS_ELEMENT_NAME": "raised at runtime; check never emits it",
    "CONFIG_ELEMENT_NOT_REGISTERED": "raised at runtime; check never emits it",
    "CONFIG_EVENT_STORE_NOT_INITIALIZED": "raised at runtime; check never emits it",
    "CONFIG_INVALID_FIELD_DEFAULTS": "raised at runtime; check never emits it",
    "CONFIG_UNRESOLVED_ENV_VAR": "raised at runtime; check never emits it",
    "INVARIANT_POST_FAILED": "raised at runtime; check never emits it",
    "INVARIANT_PRE_FAILED": "raised at runtime; check never emits it",
    "UNSUPPORTED_ELEMENT_CLASS": "raised at runtime; check never emits it",
    "USAGE_CACHE_BACKED_NO_REPOSITORY": "raised at runtime; check never emits it",
    "USAGE_DUPLICATE_DATABASE_MODEL": "raised at runtime; check never emits it",
    "USAGE_ELEMENT_NOT_REGISTERED": "raised at runtime; check never emits it",
    "USAGE_ENRICHER_NOT_CALLABLE": "raised at runtime; check never emits it",
    "USAGE_NOT_A_PROJECTION": "raised at runtime; check never emits it",
    "USAGE_REPOSITORY_ON_EVENT_SOURCED_AGGREGATE": (
        "raised at runtime; check never emits it"
    ),
    "USAGE_UNKNOWN_ELEMENT_TYPE": "raised at runtime; check never emits it",
    "VALUE_OBJECT_INVARIANT_FAILED": "raised at runtime; check never emits it",
    # kind="staleness": the fix is to regenerate the IR, a tooling step.
    "IR_STALE": "regenerate the IR; a tooling step, not a modeling convention",
    # kind="lint": each entry gives its reason.
    "DEPRECATED_ELEMENT": "deprecation notice; fix is API-specific",
    "DEPRECATED_FIELD": "deprecation notice; fix is API-specific",
    "DEPRECATED_IMPORT": "deprecation notice; fix is API-specific",
    "DEPRECATED_OPTION": "deprecation notice; fix is API-specific",
    "ADAPTER_CALL_IN_DOMAIN": "no teaching skill in the pack yet",
    "INFRA_IMPORT_IN_DOMAIN": "no teaching skill in the pack yet",
    "LOW_POOL_SIZE": "no teaching skill in the pack yet",
    "PUBLISHED_NO_EXTERNAL_BROKER": "no teaching skill in the pack yet",
}


def _lint_codes() -> set[str]:
    return {code.value for code in DiagnosticCode if REGISTRY[code].kind == "lint"}


def _coverable_codes() -> set[str]:
    return _lint_codes() - _EXCLUDED_CODES.keys()


class TestDiagnosticCodeCoverageGuard:
    def test_exclusion_list_entries_are_real_codes(self):
        # A misspelled entry would stop exempting the code it names, and the
        # real code would then fail the coverage check with a confusing message.
        unknown = _EXCLUDED_CODES.keys() - {code.value for code in DiagnosticCode}
        assert not unknown, (
            f"exclusion-list entries are not DiagnosticCode members: {sorted(unknown)}"
        )

    def test_every_exclusion_carries_a_reason(self):
        blank = {code for code, reason in _EXCLUDED_CODES.items() if not reason.strip()}
        assert not blank, f"exclusion-list entries with no reason: {sorted(blank)}"

    def test_no_lint_exclusion_is_already_taught(self):
        # Only lint exclusions count, because `check` never emits a non-lint
        # code and a skill may teach one.
        taught = set(pack.diagnostic_code_skills())
        lint_exclusions = _EXCLUDED_CODES.keys() & _lint_codes()
        contradictory = lint_exclusions & taught

        assert not contradictory, (
            "these lint codes are on the exclusion list but a skill already "
            f"teaches them: {sorted(contradictory)}. Take them off "
            "_EXCLUDED_CODES so the coverage check covers them."
        )

    def test_the_catalog_is_fully_classified(self):
        all_codes = {code.value for code in DiagnosticCode}
        coverable = _coverable_codes()
        excluded = set(_EXCLUDED_CODES)

        assert coverable.isdisjoint(excluded), (
            f"a code is both coverable and excluded: {sorted(coverable & excluded)}"
        )

        unclassified = all_codes - coverable - excluded
        assert not unclassified, (
            f"these diagnostic codes are unclassified: {sorted(unclassified)}. "
            "Either a skill teaches the code (make it kind='lint' and declare "
            "it on the skill), or name it in _EXCLUDED_CODES with the reason "
            "no skill teaches it."
        )

    def test_every_coverable_code_has_a_teaching_skill(self):
        coverable = _coverable_codes()
        # An empty coverable set would pass the check below with nothing
        # asserted.
        assert coverable, "no coverable lint codes found"

        taught = set(pack.diagnostic_code_skills())
        untaught = coverable - taught

        assert not untaught, (
            "these lint codes are neither taught by a DX-pack skill nor on the "
            f"documented exclusion list: {sorted(untaught)}. Add a teaching "
            "skill declaration, or add the code to _EXCLUDED_CODES with a "
            "reason."
        )


def test_every_declared_code_is_a_real_diagnostic_code():
    valid = {code.value for code in DiagnosticCode}
    declared = {
        code
        for skill in pack.iter_skills()
        for code in pack.skill_diagnostic_codes(skill)
    }

    # A run where no skill declares a code fails here instead of passing the
    # checks below with nothing to check.
    assert declared, "no DX-pack skill declares any diagnostic code"
    unknown = declared - valid
    assert not unknown, (
        f"DX-pack skills declare codes absent from DiagnosticCode: {sorted(unknown)}"
    )


def test_every_skill_in_the_reverse_index_exists():
    skills = set(pack.iter_skills())
    named = {name for names in pack.diagnostic_code_skills().values() for name in names}

    assert named, "the reverse index names no skills"
    dangling = named - skills
    assert not dangling, (
        f"the reverse index names skills not in the pack: {sorted(dangling)}"
    )


# These tables pin the workflow, refactor and analysis skills to their exact
# declared codes, or to an empty list. Each family keeps its own tables, so an
# edit to one family's declarations touches only that family's tables.
_FAMILY_CODE_TEACHING_SKILLS = {
    "add-field": ["UNBOUNDED_INDEXED_STRING", "UNINDEXED_FILTER_PATH"],
    "add-validation": [
        "AGGREGATE_NO_INVARIANTS",
        "POST_INIT_NEVER_CALLED",
        "VALUE_OBJECT_INVARIANT_FAILED",
    ],
    "add-read-model": ["PROJECTION_WITHOUT_PROJECTOR", "UNSOURCED_PROJECTION_FIELD"],
    "add-saga-flow": ["PROCESS_MANAGER_UNCLOSED"],
    "audit-domain": [
        "AGGREGATE_NO_INVARIANTS",
        "AGGREGATE_TOO_LARGE",
        "AGGREGATE_WITHOUT_COMMAND_HANDLER",
        "COMMAND_HANDLER_CROSS_CLUSTER",
        "CROSS_AGGREGATE_REFERENCE",
        "EVENT_HANDLER_FOREIGN_EVENT",
        "HANDLER_PERSISTS_AND_CALLS_OUT",
        "HANDLER_TOO_BROAD",
    ],
    "refactor-extract-value-object": ["VALUE_OBJECT_MUTABLE_FIELD"],
    "refactor-introduce-events": ["EVENT_WITHOUT_DATA", "UNRAISED_EVENT"],
    "refactor-move-logic-to-aggregate": ["AGGREGATE_NO_INVARIANTS"],
    "split-aggregate": ["AGGREGATE_TOO_LARGE", "CROSS_AGGREGATE_REFERENCE"],
}

_FAMILY_NO_CODE_SKILLS = [
    "add-command",
    "add-event",
    "add-use-case",
    "add-domain-service-flow",
    "add-subscriber-flow",
    "coverage-analysis",
    "generate-test-scaffold",
]


@pytest.mark.parametrize(
    ("skill", "expected"), sorted(_FAMILY_CODE_TEACHING_SKILLS.items())
)
def test_family_skill_declares_its_exact_codes(skill, expected):
    # Dropping or mistyping a code in the frontmatter fails here, where the "is
    # a real DiagnosticCode" check above can miss it.
    assert pack.skill_diagnostic_codes(skill) == expected


@pytest.mark.parametrize("skill", _FAMILY_NO_CODE_SKILLS)
def test_family_skill_that_teaches_no_code_declares_none(skill):
    # These skills compose element skills and teach no coded convention of their
    # own.
    assert pack.skill_diagnostic_codes(skill) == []


@pytest.mark.parametrize(
    ("skill", "expected"), sorted(_FAMILY_CODE_TEACHING_SKILLS.items())
)
def test_family_skill_names_every_code_it_declares_in_its_body(skill, expected):
    # build_diagnostic points a reader at each skill that declares the code.
    # The skill then has to explain the fix. The test covers only the family
    # tables, because the seed skill predates the rule.
    text = pack.read_pack_text(pack.SKILLS_DIR, skill, pack.SKILL_FILE)
    # With a leading newline, `\n---\n` would match the opening fence. `body`
    # would then hold the declared codes, and the check would pass on nothing.
    # After lstrip(), the split matches the closing fence.
    _, _, body = text.lstrip().partition("\n---\n")
    assert body, f"{skill} has no body below its frontmatter"

    missing = [code for code in expected if code not in body]
    assert not missing, (
        f"{skill} declares {missing} but never names them below its frontmatter"
    )


_EVENT_CQRS_CODE_TEACHING_SKILLS = {
    "event-sourced-aggregate": ["ES_AGGREGATE_NO_EVENTS", "ES_EVENT_MISSING_APPLY"],
    "projection": [
        "PROJECTION_WITHOUT_PROJECTOR",
        "UNSOURCED_PROJECTION_FIELD",
        "USAGE_NOT_A_PROJECTION",
    ],
    "projector": ["PROJECTOR_HANDLES_ORPHANED_EVENT"],
    "query-handler": ["QUERY_HANDLER_WITHOUT_QUERY"],
    "subscriber": ["SUBSCRIBER_NO_STREAMS", "ES_APPEND_MIXED_WITH_DATABASE_WRITE"],
    "upcaster": ["UPCASTER_GAP"],
    "process-manager": ["PROCESS_MANAGER_UNCLOSED"],
    "message-enrichment": ["USAGE_ENRICHER_NOT_CALLABLE"],
}

_EVENT_CQRS_NO_CODE_SKILLS = ["query"]


@pytest.mark.parametrize(
    ("skill", "expected"), sorted(_EVENT_CQRS_CODE_TEACHING_SKILLS.items())
)
def test_event_cqrs_skill_declares_its_exact_codes(skill, expected):
    assert pack.skill_diagnostic_codes(skill) == expected


@pytest.mark.parametrize("skill", _EVENT_CQRS_NO_CODE_SKILLS)
def test_event_cqrs_skill_that_teaches_no_code_declares_none(skill):
    assert pack.skill_diagnostic_codes(skill) == []


@pytest.mark.parametrize(
    ("skill", "expected"), sorted(_EVENT_CQRS_CODE_TEACHING_SKILLS.items())
)
def test_event_cqrs_skill_names_every_code_it_declares_in_its_body(skill, expected):
    text = pack.read_pack_text(pack.SKILLS_DIR, skill, pack.SKILL_FILE)
    # The lstrip() keeps the split on the closing fence, as in
    # test_family_skill_names_every_code_it_declares_in_its_body.
    _, _, body = text.lstrip().partition("\n---\n")
    assert body, f"{skill} has no body below its frontmatter"

    missing = [code for code in expected if code not in body]
    assert not missing, (
        f"{skill} declares {missing} but never names them below its frontmatter"
    )


_BUILDING_BLOCK_CODE_TEACHING_SKILLS = {
    "aggregate": [
        "AGGREGATE_NOT_NOUN",
        "AGGREGATE_NO_INVARIANTS",
        "AGGREGATE_TOO_LARGE",
        "AGGREGATE_WITHOUT_COMMAND_HANDLER",
        "CROSS_AGGREGATE_REFERENCE",
    ],
    "value-object": ["VALUE_OBJECT_MUTABLE_FIELD", "VALUE_OBJECT_INVARIANT_FAILED"],
    "command": ["COMMAND_NOT_IMPERATIVE", "UNUSED_COMMAND"],
    "event": [
        "EVENT_NOT_PAST_TENSE",
        "EVENT_WITHOUT_DATA",
        "UNRAISED_EVENT",
        "UNHANDLED_EVENT",
    ],
    "command-handler": [
        "COMMAND_HANDLER_CROSS_CLUSTER",
        "HANDLER_TOO_BROAD",
        "HANDLER_PERSISTS_AND_CALLS_OUT",
        "ES_APPEND_MIXED_WITH_DATABASE_WRITE",
    ],
    "event-handler": [
        "EVENT_HANDLER_FOREIGN_EVENT",
        "HANDLER_TOO_BROAD",
        "HANDLER_PERSISTS_AND_CALLS_OUT",
    ],
}

_BUILDING_BLOCK_NO_CODE_SKILLS = [
    "entity",
    "application-service",
    "domain-service",
    "repository",
    "api-endpoint",
    "custom-validator",
]

# This set lists the family's skills apart from the two lists above. Without
# it, a skill dropped from both lists would pass the partition check. No test
# would then pin that skill.
_BUILDING_BLOCK_FAMILY_SKILLS = frozenset(
    {
        "aggregate",
        "api-endpoint",
        "application-service",
        "command",
        "command-handler",
        "custom-validator",
        "domain-service",
        "entity",
        "event",
        "event-handler",
        "repository",
        "value-object",
    }
)


def test_building_block_family_lists_partition_real_skills():
    code_teaching = list(_BUILDING_BLOCK_CODE_TEACHING_SKILLS)
    named = code_teaching + _BUILDING_BLOCK_NO_CODE_SKILLS

    assert set(code_teaching).isdisjoint(_BUILDING_BLOCK_NO_CODE_SKILLS)
    assert len(named) == len(set(named)), "a skill is listed twice"
    assert set(named) == _BUILDING_BLOCK_FAMILY_SKILLS, (
        "the two lists no longer cover exactly the twelve family skills"
    )
    assert set(pack.iter_skills()) >= _BUILDING_BLOCK_FAMILY_SKILLS, (
        "a named skill is not in the pack"
    )


@pytest.mark.parametrize(
    ("skill", "expected"), sorted(_BUILDING_BLOCK_CODE_TEACHING_SKILLS.items())
)
def test_building_block_skill_declares_its_exact_codes(skill, expected):
    assert pack.skill_diagnostic_codes(skill) == expected


@pytest.mark.parametrize("skill", _BUILDING_BLOCK_NO_CODE_SKILLS)
def test_building_block_skill_that_teaches_no_code_declares_none(skill):
    # DiagnosticCode has no ENTITY_*, REPOSITORY_* or service codes.
    assert pack.skill_diagnostic_codes(skill) == []


@pytest.mark.parametrize(
    ("skill", "expected"), sorted(_BUILDING_BLOCK_CODE_TEACHING_SKILLS.items())
)
def test_building_block_skill_names_every_code_it_declares_in_its_body(skill, expected):
    text = pack.read_pack_text(pack.SKILLS_DIR, skill, pack.SKILL_FILE)
    # The lstrip() keeps the split on the closing fence, as in
    # test_family_skill_names_every_code_it_declares_in_its_body.
    _, _, body = text.lstrip().partition("\n---\n")
    assert body, f"{skill} has no body below its frontmatter"

    missing = [code for code in expected if code not in body]
    assert not missing, (
        f"{skill} declares {missing} but never names them below its frontmatter"
    )


_BUILDING_BLOCK_SKILL_CODE_PAIRS = sorted(
    (skill, code)
    for skill, codes in _BUILDING_BLOCK_CODE_TEACHING_SKILLS.items()
    for code in codes
)


@pytest.mark.parametrize(("skill", "code"), _BUILDING_BLOCK_SKILL_CODE_PAIRS)
def test_building_block_code_surfaces_its_skill(skill, code):
    # A code must route to each skill that declares it. Otherwise the
    # HANDLER_TOO_BROAD diagnostic on a broad command handler could name only
    # the event-handler skill.
    assert skill in pack.diagnostic_code_skills()[code]

    diag = build_diagnostic(
        DiagnosticCode[code],
        element="my_app.Thing",
        message=f"{code} fired.",
    )
    assert skill in diag["teaching_skills"]


def test_reverse_index_maps_the_seed_code_to_the_seed_skill():
    # Another skill may also declare the seed code, so the test asserts
    # inclusion only. The fake-pack tests pin the exact list.
    teachers = pack.diagnostic_code_skills()["AGGREGATE_NO_INVARIANTS"]

    assert "protean-overview" in teachers
    assert teachers == sorted(set(teachers))


def test_reverse_index_maps_a_family_code_to_its_skill():
    assert "PROJECTION_WITHOUT_PROJECTOR" in pack.skill_diagnostic_codes("projection")

    teachers = pack.diagnostic_code_skills()["PROJECTION_WITHOUT_PROJECTOR"]
    assert "projection" in teachers
    assert teachers == sorted(set(teachers))


def test_build_diagnostic_surfaces_teaching_skills():
    diag = build_diagnostic(
        DiagnosticCode.AGGREGATE_NO_INVARIANTS,
        element="my_app.Order",
        message="Order declares no invariants.",
    )

    assert "protean-overview" in diag["teaching_skills"]
    assert diag["teaching_skills"] == sorted(set(diag["teaching_skills"]))


def test_build_diagnostic_surfaces_a_family_teaching_skill():
    diag = build_diagnostic(
        DiagnosticCode.PROJECTION_WITHOUT_PROJECTOR,
        element="my_app.OrderSummary",
        message="OrderSummary has no projector to populate it.",
    )

    assert "projection" in diag["teaching_skills"]
    assert diag["teaching_skills"] == sorted(set(diag["teaching_skills"]))


def test_build_diagnostic_omits_teaching_skills_when_no_skill_teaches(monkeypatch):
    # The shipped pack may cover every code, so the test fakes a reverse index
    # with no entry for the code. The key is absent entirely, as with
    # resolving_operation.
    monkeypatch.setattr(
        pack, "diagnostic_code_skills", lambda: {"EVENT_WITHOUT_DATA": ["demo"]}
    )

    diag = build_diagnostic(
        DiagnosticCode.AGGREGATE_NO_INVARIANTS, element="my_app.Thing", message="msg"
    )

    assert "teaching_skills" not in diag


def test_skill_diagnostic_codes_reads_block_list(tmp_path, monkeypatch):
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "name: demo\n"
        "metadata:\n"
        "  category: x\n"
        "  diagnostic_codes:\n"
        "    - AGGREGATE_NO_INVARIANTS\n"
        "    - CROSS_AGGREGATE_REFERENCE\n"
        "---\n\n# Demo\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == [
        "AGGREGATE_NO_INVARIANTS",
        "CROSS_AGGREGATE_REFERENCE",
    ]


def test_skill_diagnostic_codes_reads_inline_list(tmp_path, monkeypatch):
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "metadata:\n"
        "  diagnostic_codes: [AGGREGATE_NO_INVARIANTS, EVENT_WITHOUT_DATA]\n"
        "---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == [
        "AGGREGATE_NO_INVARIANTS",
        "EVENT_WITHOUT_DATA",
    ]


def test_skill_diagnostic_codes_empty_without_the_key(tmp_path, monkeypatch):
    _write_skill(
        tmp_path,
        "demo",
        "---\nname: demo\nmetadata:\n  category: x\n---\n# body only\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == []


def test_metadata_block_with_no_direct_children_reads_nothing(tmp_path, monkeypatch):
    _write_skill(
        tmp_path,
        "demo",
        "---\nmetadata:\nname: demo\n---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == []


def test_block_is_read_past_a_blank_first_line_in_metadata(tmp_path, monkeypatch):
    # A blank line right after ``metadata:`` sits at the top of the block. The
    # direct-child indentation is set by the first real line past it, so the
    # diagnostic_codes key is still found.
    _write_skill(
        tmp_path,
        "demo",
        "---\nmetadata:\n\n  diagnostic_codes:\n    - AGGREGATE_NO_INVARIANTS\n---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == ["AGGREGATE_NO_INVARIANTS"]


def test_skill_diagnostic_codes_empty_without_frontmatter(tmp_path, monkeypatch):
    _write_skill(tmp_path, "demo", "# A heading, no frontmatter fence at all\n")
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == []


def test_skill_diagnostic_codes_ignores_blank_lines_before_the_fence(
    tmp_path, monkeypatch
):
    _write_skill(
        tmp_path,
        "demo",
        "\n\n---\nmetadata:\n  diagnostic_codes:\n    - AGGREGATE_NO_INVARIANTS\n---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == ["AGGREGATE_NO_INVARIANTS"]


def test_block_list_skips_a_blank_line(tmp_path, monkeypatch):
    # In YAML a block sequence continues past a blank line, so the scan has to
    # reach CROSS_AGGREGATE_REFERENCE.
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "metadata:\n"
        "  diagnostic_codes:\n"
        "    - AGGREGATE_NO_INVARIANTS\n"
        "\n"
        "    - CROSS_AGGREGATE_REFERENCE\n"
        "---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == [
        "AGGREGATE_NO_INVARIANTS",
        "CROSS_AGGREGATE_REFERENCE",
    ]


def test_block_list_skips_a_comment_line(tmp_path, monkeypatch):
    # YAML ignores a comment-only line inside a block sequence, so a comment
    # between two items does not truncate the list. The comment sits at the item
    # indentation and at column 0 to cover both shapes.
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "metadata:\n"
        "  diagnostic_codes:\n"
        "    - AGGREGATE_NO_INVARIANTS\n"
        "    # the next one is the interesting case\n"
        "# and this one is unindented\n"
        "    - CROSS_AGGREGATE_REFERENCE\n"
        "---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == [
        "AGGREGATE_NO_INVARIANTS",
        "CROSS_AGGREGATE_REFERENCE",
    ]


def test_block_list_ignores_a_comment_only_item(tmp_path, monkeypatch):
    # A bare ``- # note`` is a null entry in YAML. It adds no code and does not
    # end the list.
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "metadata:\n"
        "  diagnostic_codes:\n"
        "    - AGGREGATE_NO_INVARIANTS\n"
        "    - # placeholder, no code yet\n"
        "    - CROSS_AGGREGATE_REFERENCE\n"
        "---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == [
        "AGGREGATE_NO_INVARIANTS",
        "CROSS_AGGREGATE_REFERENCE",
    ]


def test_block_list_ignores_a_bare_null_item(tmp_path, monkeypatch):
    # A bare ``-`` is a null entry in YAML and does not end the sequence. An item
    # regex that failed to match the bare dash would stop the scan there.
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "metadata:\n"
        "  diagnostic_codes:\n"
        "    - AGGREGATE_NO_INVARIANTS\n"
        "    -\n"
        "    - CROSS_AGGREGATE_REFERENCE\n"
        "---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == [
        "AGGREGATE_NO_INVARIANTS",
        "CROSS_AGGREGATE_REFERENCE",
    ]


def test_inline_value_that_is_only_a_comment_reads_nothing(tmp_path, monkeypatch):
    # ``diagnostic_codes: # note`` is a null value in YAML, so the skill declares
    # no code.
    _write_skill(
        tmp_path,
        "demo",
        "---\nmetadata:\n  diagnostic_codes: # none yet, added later\n---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == []


def test_metadata_with_a_trailing_comment_still_opens_the_block(tmp_path, monkeypatch):
    # In ``metadata: # note`` the comment trails the key, and the indented block
    # below is the value.
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "metadata: # everything this skill teaches\n"
        "  diagnostic_codes:\n"
        "    - AGGREGATE_NO_INVARIANTS\n"
        "---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == ["AGGREGATE_NO_INVARIANTS"]


def test_key_with_a_trailing_comment_then_block_reads_the_block(tmp_path, monkeypatch):
    # In ``diagnostic_codes: # note`` the comment trails the key, and the block
    # list below is the value.
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "metadata:\n"
        "  diagnostic_codes: # the codes this skill teaches\n"
        "    - AGGREGATE_NO_INVARIANTS\n"
        "    - CROSS_AGGREGATE_REFERENCE\n"
        "---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == [
        "AGGREGATE_NO_INVARIANTS",
        "CROSS_AGGREGATE_REFERENCE",
    ]


def test_metadata_block_survives_an_unindented_comment(tmp_path, monkeypatch):
    # A comment-only line at column 0 is not a top-level key, so it does not end
    # the metadata block and the key after it is still read.
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "metadata:\n"
        "  category: orientation\n"
        "# a note about the codes below\n"
        "  diagnostic_codes:\n"
        "    - AGGREGATE_NO_INVARIANTS\n"
        "---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == ["AGGREGATE_NO_INVARIANTS"]


def test_metadata_key_is_found_past_an_unindented_comment(tmp_path, monkeypatch):
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "name: demo\n"
        "# codes this skill teaches\n"
        "metadata:\n"
        "  diagnostic_codes: [AGGREGATE_NO_INVARIANTS]\n"
        "---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == ["AGGREGATE_NO_INVARIANTS"]


def test_block_list_stops_at_a_sibling_mapping_key(tmp_path, monkeypatch):
    # A sibling mapping key at the key's own indentation ends the sequence and is
    # not swept in, even without a blank line between them.
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "metadata:\n"
        "  diagnostic_codes:\n"
        "    - AGGREGATE_NO_INVARIANTS\n"
        "  category: x\n"
        "---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == ["AGGREGATE_NO_INVARIANTS"]


def test_block_list_reads_items_at_the_key_indentation(tmp_path, monkeypatch):
    # YAML allows a block sequence at the key's own indentation. The seed skill
    # does not use that form.
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "metadata:\n"
        "  diagnostic_codes:\n"
        "  - AGGREGATE_NO_INVARIANTS\n"
        "  - CROSS_AGGREGATE_REFERENCE\n"
        "---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == [
        "AGGREGATE_NO_INVARIANTS",
        "CROSS_AGGREGATE_REFERENCE",
    ]


def test_block_list_reads_tab_indented_items(tmp_path, monkeypatch):
    # Tab-indented items under a space-indented key: measured by visual width, a
    # tab is deeper than two spaces, so the items are read rather than dropped as
    # shallower than the key.
    _write_skill(
        tmp_path,
        "demo",
        "---\nmetadata:\n  diagnostic_codes:\n\t- AGGREGATE_NO_INVARIANTS\n---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == ["AGGREGATE_NO_INVARIANTS"]


def test_block_list_stops_at_a_dedented_item(tmp_path, monkeypatch):
    # A list item dedented to the key's own indentation is outside the block and
    # is not swept in: the scan stops at the first item that is not deeper than
    # the diagnostic_codes key.
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "metadata:\n"
        "  diagnostic_codes:\n"
        "    - AGGREGATE_NO_INVARIANTS\n"
        "  - CROSS_AGGREGATE_REFERENCE\n"
        "---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == ["AGGREGATE_NO_INVARIANTS"]


def test_keys_with_a_space_before_the_colon_are_read(tmp_path, monkeypatch):
    # In YAML, ``metadata :`` with a space before the colon still names the key
    # ``metadata``.
    _write_skill(
        tmp_path,
        "demo",
        "---\nmetadata :\n  diagnostic_codes :\n    - AGGREGATE_NO_INVARIANTS\n---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == ["AGGREGATE_NO_INVARIANTS"]


def test_block_list_stops_at_an_item_shallower_than_the_key(tmp_path, monkeypatch):
    # The first item sets the sequence indentation, but only if it is at least as
    # deep as the diagnostic_codes key. An item indented less than the key is not
    # that key's sequence, so nothing is collected.
    _write_skill(
        tmp_path,
        "demo",
        "---\nmetadata:\n  diagnostic_codes:\n - AGGREGATE_NO_INVARIANTS\n---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == []


def test_diagnostic_codes_outside_metadata_are_not_read(tmp_path, monkeypatch):
    # A top-level ``diagnostic_codes`` key breaks the contract, so the skill
    # reads as teaching nothing.
    _write_skill(
        tmp_path,
        "demo",
        "---\ndiagnostic_codes:\n  - AGGREGATE_NO_INVARIANTS\n---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == []


def test_diagnostic_codes_nested_below_a_metadata_subkey_are_not_read(
    tmp_path, monkeypatch
):
    # The scan reads ``diagnostic_codes`` only as a direct child of
    # ``metadata``, so ``metadata.other.diagnostic_codes`` reads as teaching
    # nothing.
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "metadata:\n"
        "  other:\n"
        "    diagnostic_codes:\n"
        "      - AGGREGATE_NO_INVARIANTS\n"
        "---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == []


def test_metadata_block_ends_at_the_next_top_level_key(tmp_path, monkeypatch):
    # The metadata block is the run of lines indented under the key, and it ends
    # at the next top-level key. A diagnostic_codes key nested under a *later*
    # top-level key is outside metadata and is not read.
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "metadata:\n"
        "  category: orientation\n"
        "name: demo\n"
        "extra:\n"
        "  diagnostic_codes:\n"
        "    - AGGREGATE_NO_INVARIANTS\n"
        "---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == []


def test_unterminated_frontmatter_is_not_read(tmp_path, monkeypatch):
    _write_skill(
        tmp_path,
        "demo",
        "---\nmetadata:\n  diagnostic_codes:\n    - AGGREGATE_NO_INVARIANTS\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == []


def test_inline_list_strips_a_trailing_comment(tmp_path, monkeypatch):
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "metadata:\n"
        "  diagnostic_codes: [AGGREGATE_NO_INVARIANTS]  # the invariants nudge\n"
        "---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == ["AGGREGATE_NO_INVARIANTS"]


def test_block_item_strips_a_comment_and_quotes(tmp_path, monkeypatch):
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "metadata:\n"
        "  diagnostic_codes:\n"
        "    - AGGREGATE_NO_INVARIANTS  # the invariants nudge\n"
        '    - "CROSS_AGGREGATE_REFERENCE"\n'
        "---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == [
        "AGGREGATE_NO_INVARIANTS",
        "CROSS_AGGREGATE_REFERENCE",
    ]


def test_duplicate_codes_are_de_duplicated(tmp_path, monkeypatch):
    _write_skill(
        tmp_path,
        "demo",
        "---\n"
        "metadata:\n"
        "  diagnostic_codes:\n"
        "    - AGGREGATE_NO_INVARIANTS\n"
        "    - AGGREGATE_NO_INVARIANTS\n"
        "---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.skill_diagnostic_codes("demo") == ["AGGREGATE_NO_INVARIANTS"]


def test_reverse_index_de_duplicates_skill_names(monkeypatch):
    # The real iter_skills lists each skill once. The duplicate is a defensive
    # case.
    monkeypatch.setattr(pack, "iter_skills", lambda: ["alpha", "alpha"])
    monkeypatch.setattr(
        pack, "skill_diagnostic_codes", lambda name: ["AGGREGATE_NO_INVARIANTS"]
    )

    assert pack.diagnostic_code_skills() == {"AGGREGATE_NO_INVARIANTS": ["alpha"]}


def test_reverse_index_inverts_and_sorts_skill_names(tmp_path, monkeypatch):
    # The test writes beta before alpha, so the order of the result comes from
    # the sort.
    _write_skill(
        tmp_path,
        "beta",
        "---\nmetadata:\n  diagnostic_codes:\n    - CODE_X\n---\n",
    )
    _write_skill(
        tmp_path,
        "alpha",
        "---\nmetadata:\n  diagnostic_codes:\n    - CODE_X\n    - CODE_Y\n---\n",
    )
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    assert pack.diagnostic_code_skills() == {
        "CODE_X": ["alpha", "beta"],
        "CODE_Y": ["alpha"],
    }


def test_reverse_index_skips_a_skill_that_fails_to_read(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="protean.dx.pack")
    monkeypatch.setattr(pack, "iter_skills", lambda: ["good", "bad"])

    def _read(name):
        if name == "bad":
            raise OSError("unreadable skill manifest")
        return ["AGGREGATE_NO_INVARIANTS"]

    monkeypatch.setattr(pack, "skill_diagnostic_codes", _read)

    assert pack.diagnostic_code_skills() == {"AGGREGATE_NO_INVARIANTS": ["good"]}
    records = [r for r in caplog.records if r.name == "protean.dx.pack"]
    assert len(records) == 1
    assert records[0].levelno == logging.DEBUG
    assert records[0].getMessage() == "Could not read the diagnostic codes of skill bad"
    assert str(records[0].exc_info[1]) == "unreadable skill manifest"


def test_reverse_index_logs_nothing_when_every_skill_reads(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="protean.dx.pack")
    monkeypatch.setattr(pack, "iter_skills", lambda: ["good"])
    monkeypatch.setattr(
        pack, "skill_diagnostic_codes", lambda name: ["AGGREGATE_NO_INVARIANTS"]
    )

    assert pack.diagnostic_code_skills() == {"AGGREGATE_NO_INVARIANTS": ["good"]}
    assert not [r for r in caplog.records if r.name == "protean.dx.pack"]


def test_reverse_index_tolerates_pack_absent(monkeypatch):
    def _stripped():
        raise FileNotFoundError("pack data stripped from the install")

    monkeypatch.setattr(pack, "pack_files", _stripped)

    assert pack.diagnostic_code_skills() == {}


def test_reverse_index_logs_a_pack_that_cannot_be_listed(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="protean.dx.pack")

    def _stripped():
        raise FileNotFoundError("pack data stripped from the install")

    monkeypatch.setattr(pack, "pack_files", _stripped)

    assert pack.diagnostic_code_skills() == {}
    records = [r for r in caplog.records if r.name == "protean.dx.pack"]
    assert len(records) == 1
    assert records[0].levelno == logging.DEBUG
    assert records[0].getMessage() == "Could not list the skills in the pack"
    assert str(records[0].exc_info[1]) == "pack data stripped from the install"


def test_skill_diagnostic_codes_raises_when_the_manifest_is_absent(
    tmp_path, monkeypatch
):
    # The accessor answers a query about one named skill, so it raises on a
    # manifest it cannot read. The reverse index returns an empty answer, and the
    # difference is deliberate. An empty pack with no such skill is the same
    # missing-manifest case.
    monkeypatch.setattr(pack, "pack_files", lambda: tmp_path)

    with pytest.raises(FileNotFoundError):
        pack.skill_diagnostic_codes("not-a-real-skill")


def test_build_diagnostic_tolerates_pack_absent(monkeypatch):
    def _stripped():
        raise FileNotFoundError("pack data stripped from the install")

    monkeypatch.setattr(pack, "pack_files", _stripped)

    diag = build_diagnostic(
        DiagnosticCode.AGGREGATE_NO_INVARIANTS,
        element="my_app.Order",
        message="Order declares no invariants.",
    )

    assert "teaching_skills" not in diag


def test_build_diagnostic_propagates_a_reverse_index_that_raises(monkeypatch):
    # Only a missing DX pack module is tolerated. A stripped or unreadable pack
    # already degrades to an empty index inside ``diagnostic_code_skills``, so
    # an error raised by the lookup itself is a real fault and reaches the caller.
    def _boom():
        raise RuntimeError("reverse index build failed")

    monkeypatch.setattr(pack, "diagnostic_code_skills", _boom)

    with pytest.raises(RuntimeError, match="reverse index build failed"):
        build_diagnostic(
            DiagnosticCode.AGGREGATE_NO_INVARIANTS,
            element="my_app.Order",
            message="Order declares no invariants.",
        )
