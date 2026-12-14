"""Check that the release bump rewrites only version references.

`.bumpversion.toml` sets a global `search = "{current_version}"` with
`regex = false`. A file with no `search` of its own inherits it. In that file the
bump replaces every occurrence of the current version string. That includes a
mention of the same number for another reason, such as a third-party dependency
floor. This test fails on a match that pins a package other than Protean. The
maintainer then gives the file its own anchor before the release.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.no_test_domain


@pytest.fixture(scope="module")
def bump_config() -> dict:
    path = REPO / ".bumpversion.toml"
    assert path.is_file(), f"{path} is missing"
    return tomllib.loads(path.read_text(encoding="utf-8"))["tool"]["bumpversion"]


def _unanchored_files(config: dict) -> list[dict]:
    """Return the file entries that inherit the global search, which replaces every match."""
    return [entry for entry in config.get("files", []) if "search" not in entry]


class TestTheBumpOnlyTouchesVersions:
    def test_the_config_is_shaped_as_expected(self, bump_config):
        assert bump_config.get("current_version"), "no current_version configured"
        assert bump_config.get("files"), "no files configured for the bump"

    def test_every_managed_file_exists(self, bump_config):
        missing = [
            e["filename"]
            for e in bump_config["files"]
            if not (REPO / e["filename"]).is_file()
        ]
        assert not missing, f"the bump would fail on missing files: {missing}"

    def test_an_unanchored_file_has_no_third_party_pin_on_this_version(
        self, bump_config
    ):
        version = re.escape(bump_config["current_version"])
        # `name>=VERSION` / `name==VERSION`, where the name is not protean itself.
        dependency = re.compile(
            rf"""(?<!\w)(?!protean\b)([A-Za-z][\w.-]*)\s*(==|>=|~=|<=|>|<)\s*{version}"""
        )

        offenders = []
        for entry in _unanchored_files(bump_config):
            text = (REPO / entry["filename"]).read_text(encoding="utf-8")
            for number, line in enumerate(text.splitlines(), 1):
                match = dependency.search(line)
                if match:
                    offenders.append(
                        f"{entry['filename']}:{number} pins {match.group(1)!r}"
                    )

        assert not offenders, (
            "These files inherit the unanchored global search, and contain the "
            "current version as a dependency pin on something other than "
            "Protean. The next release bump would rewrite that pin:\n  "
            + "\n  ".join(offenders)
            + "\nGive the file its own `search`/`replace` in .bumpversion.toml."
        )


class TestReleaseCandidateVersions:
    @pytest.fixture(scope="class")
    def version_config(self):
        from bumpversion.config import get_configuration

        return get_configuration(REPO / ".bumpversion.toml").version_config

    @pytest.mark.parametrize("version", ["0.19.0", "0.19.0rc1", "0.19.0rc12"])
    def test_a_version_parses_and_writes_back_unchanged(self, version_config, version):
        parsed = version_config.parse(version)
        assert version_config.serialize(parsed, {}) == version

    def test_an_rc_bump_moves_to_the_next_candidate(self, version_config):
        parsed = version_config.parse("0.19.0rc1")
        assert version_config.serialize(parsed.bump("rc"), {}) == "0.19.0rc2"

    @pytest.mark.parametrize("current", ["0.19.0", "0.19.0rc2"])
    def test_a_patch_bump_drops_the_candidate_suffix(self, version_config, current):
        parsed = version_config.parse(current)
        assert version_config.serialize(parsed.bump("patch"), {}) == "0.19.1"


class TestReleaseCandidateTransitions:
    """The bump commands in the release runbook produce the versions the runbook names."""

    @pytest.fixture(scope="class")
    def config(self):
        from bumpversion.config import get_configuration

        return get_configuration(REPO / ".bumpversion.toml")

    @pytest.mark.parametrize(
        ("current", "part", "new_version", "expected"),
        [
            ("0.18.2", None, "0.19.0rc1", "0.19.0rc1"),
            ("0.19.0rc1", "rc", None, "0.19.0rc2"),
            ("0.19.0rc2", None, "0.19.0", "0.19.0"),
        ],
    )
    def test_a_release_step_writes_the_expected_version(
        self, config, current, part, new_version, expected
    ):
        from bumpversion.bump import get_next_version

        parsed = config.version_config.parse(current)
        next_version = get_next_version(parsed, config, part, new_version)
        assert config.version_config.serialize(next_version, {}) == expected
