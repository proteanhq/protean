"""Check that the published CLI envelope schema matches the packaged one byte for byte.

Edits go to the packaged copy under ``src/protean/cli/schema/vX/``. The docs
site serves the copy under ``docs/assets/cli/vX/``.
"""

import json
from pathlib import Path

import pytest

# This file is tests/cli/test_schema_publication.py, so parents[2] is the repo root.
_REPO_ROOT = Path(__file__).resolve().parents[2]
_PACKAGED_SCHEMA_ROOT = _REPO_ROOT / "src" / "protean" / "cli" / "schema"
_PUBLISHED_SCHEMA_ROOT = _REPO_ROOT / "docs" / "assets" / "cli"


def _packaged_schema_files() -> list[Path]:
    return sorted(_PACKAGED_SCHEMA_ROOT.glob("v*/envelope.schema.json"))


@pytest.mark.no_test_domain
class TestSchemaPublication:
    def test_at_least_one_packaged_schema_exists(self):
        # Without this, the parametrized tests below pass vacuously when the
        # glob returns nothing, such as after a moved directory.
        packaged = _packaged_schema_files()
        assert len(packaged) > 0, (
            f"Expected packaged schemas under {_PACKAGED_SCHEMA_ROOT} but found none"
        )

    @pytest.mark.parametrize(
        "packaged_schema",
        _packaged_schema_files(),
        ids=lambda p: p.parent.name,
    )
    def test_published_copy_exists(self, packaged_schema: Path):
        published = (
            _PUBLISHED_SCHEMA_ROOT
            / packaged_schema.parent.name
            / "envelope.schema.json"
        )
        assert published.is_file(), (
            f"Packaged schema {packaged_schema} has no published copy at "
            f"{published}. Publish it by copying the packaged schema verbatim."
        )

    @pytest.mark.parametrize(
        "packaged_schema",
        _packaged_schema_files(),
        ids=lambda p: p.parent.name,
    )
    def test_published_copy_is_byte_identical(self, packaged_schema: Path):
        published = (
            _PUBLISHED_SCHEMA_ROOT
            / packaged_schema.parent.name
            / "envelope.schema.json"
        )
        assert published.read_bytes() == packaged_schema.read_bytes(), (
            f"Published schema {published} has drifted from packaged schema "
            f"{packaged_schema}. Re-sync by copying the packaged schema verbatim."
        )

    @pytest.mark.parametrize(
        "packaged_schema",
        _packaged_schema_files(),
        ids=lambda p: p.parent.name,
    )
    def test_schema_id_is_the_url_it_is_served_from(self, packaged_schema: Path):
        # mkdocs serves ``docs/assets/cli/<version>/envelope.schema.json`` at this URL.
        version_dir = packaged_schema.parent.name
        schema = json.loads(packaged_schema.read_text(encoding="utf-8"))
        assert schema["$id"] == (
            f"https://docs.proteanhq.com/assets/cli/{version_dir}/envelope.schema.json"
        )
