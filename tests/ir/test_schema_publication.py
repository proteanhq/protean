"""The published IR schema must stay a byte-identical copy of the runtime schema.

``IRBuilder`` writes against the runtime schema in
``src/protean/ir/schema/vX/schema.json``. The example IR files in
``src/protean/ir/examples`` validate against it. Consumers download the copy in
``docs/assets/ir/vX/schema.json``. These tests run in the core suite and in CI.
They fail when a runtime schema change lands without a re-published docs copy.
"""

import hashlib
import json
from pathlib import Path

import pytest

from protean.ir import SCHEMA_URL, load_schema

# This file is two directories below the repo root.
_REPO_ROOT = Path(__file__).resolve().parents[2]
_RUNTIME_SCHEMA_ROOT = _REPO_ROOT / "src" / "protean" / "ir" / "schema"
_PUBLISHED_SCHEMA_ROOT = _REPO_ROOT / "docs" / "assets" / "ir"


# IR files that earlier releases wrote validate against these schemas, so they never change.
_RELEASED_SCHEMAS = {
    "v0.1.0": "52c31decdbd448d423c42f5b6b2f421dd0d5dd83fd24aca659dfc781ee214f9d",
    "v0.2.0": "2862f31e85519153a0a2bfbb52456db8742afb2044ace5d661a805078dbf2870",
    "v0.3.0": "750d5f44ae4a47664d7148d8f5a8db656030820cd751a07cd8b76b427b35d6c8",
    "v0.4.0": "44485b04e9aa7eaba3bf219ec43abd7b8b9aacc55e5cbc294cc47e2604273506",
}


def _runtime_schema_files() -> list[Path]:
    return sorted(_RUNTIME_SCHEMA_ROOT.glob("v*/schema.json"))


@pytest.mark.no_test_domain
class TestSchemaPublication:
    def test_at_least_one_runtime_schema_exists(self):
        # The parametrized tests below pass with nothing to check when the glob
        # returns nothing, for example after a directory move.
        runtime = _runtime_schema_files()
        assert len(runtime) > 0, (
            f"Expected runtime schemas under {_RUNTIME_SCHEMA_ROOT} but found none"
        )

    @pytest.mark.parametrize(
        "runtime_schema",
        _runtime_schema_files(),
        ids=lambda p: p.parent.name,
    )
    def test_published_copy_is_byte_identical(self, runtime_schema: Path):
        version_dir = runtime_schema.parent.name
        published = _PUBLISHED_SCHEMA_ROOT / version_dir / "schema.json"
        assert published.exists(), (
            f"Runtime schema {runtime_schema} has no published copy at {published}. "
            "Publish it by copying the runtime schema verbatim."
        )
        assert published.read_bytes() == runtime_schema.read_bytes(), (
            f"Published schema {published} has drifted from runtime schema "
            f"{runtime_schema}. Re-sync by copying the runtime schema verbatim."
        )

    @pytest.mark.parametrize(
        "runtime_schema",
        _runtime_schema_files(),
        ids=lambda p: p.parent.name,
    )
    def test_schema_id_is_the_url_it_is_served_from(self, runtime_schema: Path):
        # mkdocs serves ``docs/assets/ir/<version>/schema.json`` at this URL.
        version_dir = runtime_schema.parent.name
        schema = json.loads(runtime_schema.read_text(encoding="utf-8"))
        assert schema["$id"] == (
            f"https://docs.proteanhq.com/assets/ir/{version_dir}/schema.json"
        )

    @pytest.mark.parametrize("version", sorted(_RELEASED_SCHEMAS))
    def test_a_released_schema_never_changes(self, version):
        text = (_RUNTIME_SCHEMA_ROOT / version / "schema.json").read_text("utf-8")

        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()

        assert digest == _RELEASED_SCHEMAS[version]

    def test_schema_url_is_the_current_schema_id(self):
        assert load_schema()["$id"] == SCHEMA_URL
