from __future__ import annotations

import re
import textwrap
import tomllib
from pathlib import Path
from typing import Any

import pytest

from protean import Domain
from protean.domain.validation import DomainValidator
from protean.server.subscription.profiles import (
    BUILTIN_PROFILE_NAMES,
    SUBSCRIPTION_CONFIG_FIELDS,
)

# These tests read a markdown file and static metadata and need no domain, so
# they skip the autouse fixture that builds one per test.
pytestmark = pytest.mark.no_test_domain

DOCS = Path(__file__).resolve().parents[2] / "docs"
CONFIG_REFERENCE = DOCS / "reference" / "server" / "configuration.md"
TUNING_GUIDE = DOCS / "guides" / "server" / "tuning-subscriptions.md"

CONFIG_FIELDS = sorted(SUBSCRIPTION_CONFIG_FIELDS)


@pytest.fixture(scope="module")
def reference_text() -> str:
    assert CONFIG_REFERENCE.is_file(), f"{CONFIG_REFERENCE} is missing"
    return CONFIG_REFERENCE.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def guide_text() -> str:
    assert TUNING_GUIDE.is_file(), f"{TUNING_GUIDE} is missing"
    return TUNING_GUIDE.read_text(encoding="utf-8")


class TestConfigKeysAreDocumented:
    def test_there_are_fields_to_check(self):
        # Without this, an import or refactor that empties the field list would
        # turn every parametrised case below into a silent pass.
        assert len(CONFIG_FIELDS) >= 10

    @pytest.mark.parametrize("field", CONFIG_FIELDS)
    def test_field_appears_in_the_configuration_reference(self, field, reference_text):
        assert field in reference_text, (
            f"`{field}` is a SubscriptionConfig option but does not appear in "
            f"docs/reference/server/configuration.md. Document it there."
        )


class TestProfilesAreDocumented:
    @pytest.mark.parametrize("profile", sorted(BUILTIN_PROFILE_NAMES))
    def test_profile_appears_in_the_configuration_reference(
        self, profile, reference_text
    ):
        assert profile in reference_text, (
            f"Built-in profile '{profile}' is not named in "
            f"docs/reference/server/configuration.md."
        )

    @pytest.mark.parametrize("profile", sorted(BUILTIN_PROFILE_NAMES))
    def test_profile_appears_in_the_tuning_guide(self, profile, guide_text):
        assert profile in guide_text, (
            f"Built-in profile '{profile}' is not named in the tuning guide, so "
            f"a reader choosing a profile would not know it exists."
        )


class TestTuningGuideCoversTheTuningFeatures:
    @pytest.mark.parametrize(
        "topic",
        [
            'profile = "batch"',
            "server.profiles",
            "circuit_breaker_threshold",
            "sequential_by",
            "protean subscriptions status",
        ],
    )
    def test_guide_covers(self, topic, guide_text):
        assert topic in guide_text, f"The tuning guide does not mention {topic!r}."


class TestCustomProfileFieldListIsCurrent:
    """The reference's allowed-field list once left out both circuit breaker keys.

    A reader would then think those keys could be set only per handler. The
    per-field test missed the gap, because the names appear elsewhere on the
    page. This test reads the list itself.
    """

    def test_every_allowed_field_appears_in_the_allowed_list(self, reference_text):
        from protean.server.subscription.profiles import PROFILE_FIELDS

        # On a missing paragraph `find` returns -1, and the assertion below
        # reports that the paragraph moved. `index` would raise a bare
        # `ValueError` several frames down.
        start = reference_text.find("**Allowed fields.**")
        assert start != -1, (
            "The reference no longer has an '**Allowed fields.**' paragraph. "
            "Point this test at wherever the allowed set is now listed."
        )
        end = reference_text.find("**Validation**", start)
        assert end != -1, (
            "'**Allowed fields.**' is no longer followed by '**Validation**', "
            "so this test cannot tell where the list ends."
        )
        listed = reference_text[start:end]

        missing = sorted(f for f in PROFILE_FIELDS if f"`{f}`" not in listed)
        assert not missing, (
            "A custom profile may set these fields, but the 'Allowed fields' "
            f"paragraph in the reference does not list them: {missing}"
        )


def _documented_toml() -> list[tuple[str, str]]:
    """Return the id and text of each TOML file or block in ``docs_src`` and ``docs``.

    Migration guides and ADRs show the settings of their release, so they are out.
    """
    found = [
        (str(path.relative_to(DOCS.parent)), path.read_text(encoding="utf-8"))
        for path in sorted((DOCS.parent / "docs_src").rglob("*.toml"))
    ]
    for path in sorted(DOCS.rglob("*.md")):
        name = str(path.relative_to(DOCS.parent))
        if name.startswith(("docs/reference/migration/", "docs/adr/")):
            continue
        blocks = re.findall(
            r"^( *)```toml[^\n]*\n(.*?)^\1```",
            path.read_text(encoding="utf-8"),
            re.DOTALL | re.MULTILINE,
        )
        found.extend(
            (f"{name}-{number}", textwrap.dedent(body))
            for number, (_, body) in enumerate(blocks)
            if "--8<--" not in body
        )
    return found


def _server_tables(text: str) -> list[dict[str, Any]]:
    """Return the ``[server]`` table and each ``[<environment>.server]`` table."""
    config = tomllib.loads(text)
    tables = [config, *(value for value in config.values() if isinstance(value, dict))]
    return [
        table["server"] for table in tables if isinstance(table.get("server"), dict)
    ]


class TestDocumentedServerKeysAreRead:
    """Protean reads every server key that the docs show (#2953)."""

    def test_no_documented_key_is_unknown(self, caplog):
        tables = [
            (name, table)
            for name, text in _documented_toml()
            if "server" in text
            for table in _server_tables(text)
        ]
        assert len(tables) > 0

        unknown = {}
        for name, table in tables:
            caplog.clear()
            domain = Domain(name="DocumentedKeys")
            domain.config["server"].update(table)
            DomainValidator(domain)._warn_unknown_server_keys()
            if caplog.messages:
                unknown[name] = list(caplog.messages)

        assert unknown == {}
