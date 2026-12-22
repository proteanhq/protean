"""Tests for ``scripts/docs_versions.py``, which the docs workflow runs.

Each test builds its input in a temporary folder, so no test writes to the
repository or runs git.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.no_test_domain

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "docs_versions", ROOT / "scripts" / "docs_versions.py"
)
docs_versions = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(docs_versions)

TAGS = ["v0.17.0", "v0.17.1", "v0.18.0rc1", "v0.18.0", "v0.18.2", "v0.19.0rc1"]


class TestDocsVersion:
    def test_a_final_release_of_the_newest_minor_becomes_latest(self):
        assert docs_versions.docs_version("v0.19.0", [*TAGS, "v0.19.0"]) == {
            "version": "0.19",
            "channel": "release",
            "latest": "true",
            "publish": "true",
        }

    def test_a_patch_of_the_newest_minor_stays_latest(self):
        assert docs_versions.docs_version("v0.18.3", TAGS)["latest"] == "true"

    def test_a_patch_of_an_older_minor_leaves_latest_alone(self):
        result = docs_versions.docs_version("v0.17.2", TAGS)
        assert result["version"] == "0.17"
        assert result["latest"] == "false"

    def test_a_release_candidate_publishes_its_minor_without_latest(self):
        assert docs_versions.docs_version("v0.19.0rc1", TAGS) == {
            "version": "0.19",
            "channel": "pre",
            "latest": "false",
            "publish": "true",
        }

    def test_a_tag_missing_from_the_tag_list_still_counts(self):
        assert docs_versions.docs_version("v0.20.0", TAGS)["latest"] == "true"

    def test_an_older_patch_skips_once_a_newer_patch_is_tagged(self):
        result = docs_versions.docs_version("v0.18.0", TAGS)
        assert result["publish"] == "false"
        assert result["latest"] == "false"

    def test_a_minor_stops_being_latest_once_a_newer_minor_is_released(self):
        result = docs_versions.docs_version("v0.18.2", [*TAGS, "v0.19.0"])
        assert result == {
            "version": "0.18",
            "channel": "release",
            "latest": "false",
            "publish": "true",
        }

    def test_a_release_candidate_skips_once_its_minor_has_a_final_release(self):
        result = docs_versions.docs_version("v0.18.3rc1", TAGS)
        assert result["publish"] == "false"

    def test_a_release_candidate_skips_once_a_newer_candidate_is_tagged(self):
        tags = [*TAGS, "v0.19.0rc2"]
        assert docs_versions.docs_version("v0.19.0rc1", tags)["publish"] == "false"
        assert docs_versions.docs_version("v0.19.0rc2", tags)["publish"] == "true"

    def test_a_beta_orders_before_a_release_candidate(self):
        tags = [*TAGS, "v0.19.0b1"]
        assert docs_versions.docs_version("v0.19.0b1", tags)["publish"] == "false"

    def test_a_tag_that_is_not_a_release_raises(self):
        with pytest.raises(ValueError, match="not a release tag"):
            docs_versions.docs_version("nightly", TAGS)


class TestPrepare:
    def checkout(self, tmp_path: Path, config: str, template: str | None) -> Path:
        (tmp_path / "mkdocs.yml").write_text(config)
        if template is not None:
            overrides = tmp_path / "docs" / "overrides"
            overrides.mkdir(parents=True)
            (overrides / "main.html").write_text(template)
        return tmp_path

    def test_a_checkout_that_uses_mike_is_left_alone(self, tmp_path):
        checkout = self.checkout(
            tmp_path, "extra:\n  version:\n    provider: mike\n", None
        )
        assert docs_versions.prepare(checkout) == "mkdocs.yml"
        assert not (checkout / docs_versions.OVERLAY_CONFIG).exists()
        assert not (checkout / "docs").exists()

    def test_an_older_checkout_gets_the_overlay_config(self, tmp_path):
        checkout = self.checkout(tmp_path, "site_name: Protean\n", None)
        assert docs_versions.prepare(checkout) == docs_versions.OVERLAY_CONFIG
        overlay = (checkout / docs_versions.OVERLAY_CONFIG).read_text()
        assert "INHERIT: mkdocs.yml" in overlay
        assert "provider: mike" in overlay
        assert "docs_channel: !ENV [PROTEAN_DOCS_CHANNEL, release]" in overlay

    def test_a_missing_template_is_created_with_the_banner(self, tmp_path):
        checkout = self.checkout(tmp_path, "site_name: Protean\n", None)
        docs_versions.prepare(checkout)
        template = (checkout / "docs" / "overrides" / "main.html").read_text()
        assert template.startswith('{% extends "base.html" %}')
        assert "{% block outdated %}" in template

    def test_an_existing_template_keeps_its_content_and_gets_the_banner(self, tmp_path):
        original = '{% extends "base.html" %}\n{% block htmltitle %}x{% endblock %}\n'
        checkout = self.checkout(tmp_path, "site_name: Protean\n", original)
        docs_versions.prepare(checkout)
        template = (checkout / "docs" / "overrides" / "main.html").read_text()
        assert template.startswith(original.rstrip())
        assert template.count("{% block outdated %}") == 1

    def test_the_banner_matches_the_one_on_main(self, tmp_path):
        checkout = self.checkout(tmp_path, "site_name: Protean\n", None)
        docs_versions.prepare(checkout)
        template = (checkout / "docs" / "overrides" / "main.html").read_text()
        on_main = docs_versions.BANNER_BLOCK.search(
            docs_versions.BANNER_SOURCE.read_text()
        )
        assert on_main.group(0) in template

    def test_the_banner_script_matches_the_one_on_main(self, tmp_path):
        checkout = self.checkout(tmp_path, "site_name: Protean\n", None)
        docs_versions.prepare(checkout)
        script = (checkout / docs_versions.BANNER_SCRIPT).read_text()
        assert script == (docs_versions.REPO / docs_versions.BANNER_SCRIPT).read_text()
        assert 'new URL("{{ base_url }}",location)' in script


class TestAssemble:
    def page(self, root: Path, version: str, path: str = "") -> None:
        folder = root / version / path
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "index.html").write_text(f"{version} {path}")

    def gh_pages(self, tmp_path: Path, *, with_latest: bool = True) -> Path:
        root = tmp_path / "gh-pages"
        root.mkdir()
        versions = [{"version": "dev", "title": "dev", "aliases": []}]
        self.page(root, "dev")
        self.page(root, "dev", "guides")
        self.page(root, "dev", "guides/new-page")
        (root / "dev" / "llms.txt").write_text("dev llms")
        if with_latest:
            versions.append({"version": "0.18", "title": "0.18", "aliases": ["latest"]})
            self.page(root, "0.18")
            self.page(root, "0.18", "guides")
            (root / "0.18" / "llms.txt").write_text("0.18 llms")
            (root / "latest").symlink_to("0.18")
        (root / "versions.json").write_text(json.dumps(versions))
        return root

    def redirect_target(self, page: Path) -> str:
        text = page.read_text()
        return text.split("url=/", 1)[1].split('"', 1)[0]

    def test_the_root_opens_latest(self, tmp_path):
        out = tmp_path / "site"
        docs_versions.assemble(self.gh_pages(tmp_path), out)
        assert self.redirect_target(out / "index.html") == "latest/"

    def test_the_root_opens_dev_before_any_release_is_published(self, tmp_path):
        out = tmp_path / "site"
        docs_versions.assemble(self.gh_pages(tmp_path, with_latest=False), out)
        assert self.redirect_target(out / "index.html") == "dev/"
        assert self.redirect_target(out / "guides" / "index.html") == "dev/guides/"

    def test_an_alias_becomes_a_real_folder(self, tmp_path):
        out = tmp_path / "site"
        docs_versions.assemble(self.gh_pages(tmp_path), out)
        assert not (out / "latest").is_symlink()
        assert (out / "latest" / "guides" / "index.html").read_text() == "0.18 guides"

    def test_a_page_in_latest_redirects_there(self, tmp_path):
        out = tmp_path / "site"
        docs_versions.assemble(self.gh_pages(tmp_path), out)
        assert self.redirect_target(out / "guides" / "index.html") == "latest/guides/"

    def test_a_page_only_in_dev_redirects_to_dev(self, tmp_path):
        out = tmp_path / "site"
        docs_versions.assemble(self.gh_pages(tmp_path), out)
        target = self.redirect_target(out / "guides" / "new-page" / "index.html")
        assert target == "dev/guides/new-page/"

    def test_version_folders_are_left_as_published(self, tmp_path):
        out = tmp_path / "site"
        docs_versions.assemble(self.gh_pages(tmp_path), out)
        assert (out / "dev" / "index.html").read_text() == "dev "
        assert (out / "0.18" / "index.html").read_text() == "0.18 "

    def test_root_files_come_from_latest(self, tmp_path):
        out = tmp_path / "site"
        docs_versions.assemble(self.gh_pages(tmp_path), out)
        assert (out / "llms.txt").read_text() == "0.18 llms"

    def test_the_changelog_feed_stays_at_the_root(self, tmp_path):
        root = self.gh_pages(tmp_path)
        (root / "0.18" / "changelog.xml").write_text("0.18 feed")
        out = tmp_path / "site"
        docs_versions.assemble(root, out)
        assert (out / "changelog.xml").read_text() == "0.18 feed"

    def test_the_root_serves_every_schema_version(self, tmp_path):
        root = self.gh_pages(tmp_path)
        for version, schemas in (("0.18", ["v0.3.0"]), ("dev", ["v0.3.0", "v0.4.0"])):
            for schema in schemas:
                folder = root / version / "assets" / "ir" / schema
                folder.mkdir(parents=True)
                (folder / "schema.json").write_text(f"{version} {schema}")
        out = tmp_path / "site"
        docs_versions.assemble(root, out)
        ir = out / "assets" / "ir"
        assert (ir / "v0.3.0" / "schema.json").read_text() == "0.18 v0.3.0"
        assert (ir / "v0.4.0" / "schema.json").read_text() == "dev v0.4.0"

    def test_the_root_keeps_a_schema_only_an_older_release_has(self, tmp_path):
        root = self.gh_pages(tmp_path)
        versions = json.loads((root / "versions.json").read_text())
        versions.append({"version": "0.17", "title": "0.17", "aliases": []})
        (root / "versions.json").write_text(json.dumps(versions))
        self.page(root, "0.17")
        for version, schema in (
            ("0.17", "v0.2.0"),
            ("0.17", "v0.3.0"),
            ("0.18", "v0.3.0"),
        ):
            folder = root / version / "assets" / "ir" / schema
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "schema.json").write_text(f"{version} {schema}")
        out = tmp_path / "site"
        docs_versions.assemble(root, out)
        ir = out / "assets" / "ir"
        assert (ir / "v0.2.0" / "schema.json").read_text() == "0.17 v0.2.0"
        assert (ir / "v0.3.0" / "schema.json").read_text() == "0.18 v0.3.0"


def job(name: str, conclusion: str, steps: int) -> dict:
    return {"name": name, "conclusion": conclusion, "steps": [{}] * steps}


class TestDeployReplaced:
    def test_a_deploy_cancelled_while_waiting_was_replaced(self):
        jobs = [job("publish", "success", 18), job("deploy", "cancelled", 0)]
        assert docs_versions.deploy_replaced("success", jobs)

    def test_a_rerun_without_the_publish_job_still_counts_as_replaced(self):
        jobs = [job("deploy", "cancelled", 0)]
        assert docs_versions.deploy_replaced("success", jobs)

    def test_a_deploy_that_ran_out_of_time_was_not_replaced(self):
        jobs = [job("publish", "success", 18), job("deploy", "cancelled", 4)]
        assert not docs_versions.deploy_replaced("success", jobs)

    def test_a_failed_deploy_was_not_replaced(self):
        jobs = [job("publish", "success", 18), job("deploy", "failure", 4)]
        assert not docs_versions.deploy_replaced("success", jobs)

    def test_a_failed_publish_is_never_treated_as_replaced(self):
        jobs = [job("publish", "failure", 9), job("deploy", "cancelled", 0)]
        assert not docs_versions.deploy_replaced("failure", jobs)

    def test_a_run_with_no_deploy_job_was_not_replaced(self):
        assert not docs_versions.deploy_replaced(
            "success", [job("publish", "success", 9)]
        )

    def test_the_command_prints_a_github_output_line(self, tmp_path, capsys):
        jobs = [job("publish", "success", 18), job("deploy", "cancelled", 0)]
        path = tmp_path / "jobs.json"
        path.write_text(json.dumps({"total_count": 2, "jobs": jobs}))
        assert docs_versions.main(["replaced", "success", str(path)]) == 0
        assert capsys.readouterr().out == "replaced=true\n"
