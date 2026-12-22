#!/usr/bin/env python3
"""Support the versioned docs site that `mike` keeps on the `gh-pages` branch.

    uv run python scripts/docs_versions.py tag v0.19.0
    uv run python scripts/docs_versions.py prepare <checkout>
    uv run python scripts/docs_versions.py assemble <gh-pages checkout> <out dir>
    uv run python scripts/docs_versions.py replaced <publish result> <jobs.json>

`tag` prints the docs version, channel, whether the tag becomes `latest` and
whether it publishes at all, as `key=value` lines for `$GITHUB_OUTPUT`. `prepare` adds the version selector and
the version banner, with its script, to a checkout of an older release, and prints the config file
to build it with. `assemble` copies the published versions into a Pages artifact
and adds the site root: a redirect to the default version, a redirect for every
page URL from before the docs were versioned, the files crawlers expect at the
root, the changelog feed and the schema files that released code links to.

`replaced` prints whether a newer deploy replaced this run's deploy, as a
`replaced=` line for `$GITHUB_OUTPUT`. It takes the publish job's result and
the run attempt's jobs as the GitHub API lists them.

`.github/workflows/docs.yml` runs all four.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
BANNER_SOURCE = REPO / "docs" / "overrides" / "main.html"
BANNER_SCRIPT = (
    Path("docs") / "overrides" / "partials" / "javascripts" / "outdated.html"
)

OVERLAY_CONFIG = "mkdocs.versioned.yml"
OVERLAY = """\
INHERIT: mkdocs.yml
extra:
  version:
    provider: mike
    default: latest
    alias: true
  docs_channel: !ENV [PROTEAN_DOCS_CHANNEL, release]
"""

ROOT_FILES = (
    "llms.txt",
    "llms-full.txt",
    "sitemap.xml",
    "sitemap.xml.gz",
    "changelog.xml",
)
# Released code names these schema URLs at the root, one folder per schema
# version, so the root keeps every schema version that any copy publishes.
SCHEMA_DIRS = ("assets/ir", "assets/cli", "assets/scaffold")

REDIRECT = """\
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>Redirecting</title>
<link rel="canonical" href="/{target}">
<meta name="robots" content="noindex">
<script>location.replace("/{target}" + location.search + location.hash)</script>
<meta http-equiv="refresh" content="0; url=/{target}">
</head>
</html>
"""

TAG = re.compile(
    r"^v(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)"
    r"(?:(?P<pre>a|b|rc)(?P<pre_number>\d+))?$"
)
PRE_ORDER = {"a": 0, "b": 1, "rc": 2}
BANNER_BLOCK = re.compile(r"\{% block outdated %\}.*?\{% endblock %\}", re.DOTALL)


def _minor(match: re.Match[str]) -> tuple[int, int]:
    return int(match["major"]), int(match["minor"])


def _release_order(match: re.Match[str]) -> tuple[int, ...]:
    if not match["pre"]:
        return (int(match["patch"]), 1, 0, 0)
    return (int(match["patch"]), 0, PRE_ORDER[match["pre"]], int(match["pre_number"]))


def docs_version(tag: str, tags: list[str]) -> dict[str, str]:
    """Return the docs version, channel, `latest` flag and `publish` flag for a tag.

    A tag publishes when it is the newest release of its minor. Once a minor
    has a final release, only final releases count, so a later release
    candidate never replaces final docs. A tag becomes `latest` when it is a
    final release of the newest minor that has a final release. Raises
    ValueError for a tag that is not a release tag.
    """
    match = TAG.match(tag)
    if not match:
        raise ValueError(f"{tag} is not a release tag such as v0.19.0 or v0.19.0rc1")
    is_final = not match["pre"]
    releases = [m for m in map(TAG.match, {*tags, tag}) if m]
    finals = [m for m in releases if not m["pre"]]
    same_minor = [m for m in releases if _minor(m) == _minor(match)]
    if any(not m["pre"] for m in same_minor):
        same_minor = [m for m in same_minor if not m["pre"]]
    is_newest = match.group(0) == max(same_minor, key=_release_order).group(0)
    is_latest = is_final and is_newest and _minor(match) == max(map(_minor, finals))
    major, minor = _minor(match)
    return {
        "version": f"{major}.{minor}",
        "channel": "release" if is_final else "pre",
        "latest": "true" if is_latest else "false",
        "publish": "true" if is_newest else "false",
    }


def prepare(checkout: Path) -> str:
    """Make an older checkout build with the version selector and banner.

    Leaves a checkout whose `mkdocs.yml` already uses `mike` untouched. Returns
    the config file to pass to `mike deploy --config-file`.
    """
    if "provider: mike" in (checkout / "mkdocs.yml").read_text():
        return "mkdocs.yml"
    (checkout / OVERLAY_CONFIG).write_text(OVERLAY)
    block = BANNER_BLOCK.search(BANNER_SOURCE.read_text())
    if block is None:
        raise RuntimeError(f"{BANNER_SOURCE} has no outdated block")
    template = checkout / "docs" / "overrides" / "main.html"
    template.parent.mkdir(parents=True, exist_ok=True)
    existing = (
        template.read_text() if template.exists() else '{% extends "base.html" %}\n'
    )
    if "block outdated" not in existing:
        template.write_text(f"{existing.rstrip()}\n\n{block.group(0)}\n")
    script = checkout / BANNER_SCRIPT
    script.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REPO / BANNER_SCRIPT, script)
    return OVERLAY_CONFIG


def _version_names(site: Path) -> tuple[set[str], str]:
    """Return every version and alias name, and the version the root opens."""
    versions = json.loads((site / "versions.json").read_text())
    names = {v["version"] for v in versions} | {
        a for v in versions for a in v["aliases"]
    }
    default = "latest" if "latest" in names else "dev"
    return names, default


def _page_dirs(version_dir: Path) -> set[str]:
    return {
        page.parent.relative_to(version_dir).as_posix()
        for page in version_dir.rglob("index.html")
        if page.parent != version_dir
    }


def _write_redirect(path: Path, target: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(REDIRECT.format(target=target))


def assemble(gh_pages: Path, out: Path) -> int:
    """Copy `gh_pages` into `out` with symlinks resolved, and write the site root.

    Each page URL that `latest` or `dev` serves also gets a redirect at the root,
    to `latest` when it has the page and to `dev` otherwise. The root also gets
    the crawler files, the changelog feed and every schema version. Returns the
    number of root redirects written.
    """
    shutil.copytree(
        gh_pages, out, symlinks=False, ignore=shutil.ignore_patterns(".git")
    )
    names, default = _version_names(out)
    _write_redirect(out / "index.html", f"{default}/")
    newest = _page_dirs(out / default)
    unreleased = _page_dirs(out / "dev") - newest if (out / "dev").is_dir() else set()
    count = 0
    for version, pages in ((default, newest), ("dev", unreleased)):
        for page in pages:
            if page.split("/")[0] not in names:
                _write_redirect(out / page / "index.html", f"{version}/{page}/")
                count += 1
    for name in ROOT_FILES:
        source = next(
            (out / v / name for v in (default, "dev") if (out / v / name).is_file()),
            None,
        )
        if source is not None:
            shutil.copyfile(source, out / name)
    _copy_schemas(out, default)
    return count


def _copy_schemas(out: Path, default: str) -> None:
    """Merge each schema folder of every published version into the root.

    Versions are copied in the reverse of `versions.json` order, so a newer
    version wins over an older one, and `default` is copied last, so it wins
    over every other version.
    """
    versions = [v["version"] for v in json.loads((out / "versions.json").read_text())]
    order = [v for v in reversed(versions) if v != default] + [default]
    for folder in SCHEMA_DIRS:
        for version in order:
            source = out / version / folder
            if source.is_dir():
                shutil.copytree(source, out / folder, dirs_exist_ok=True)


def _release_tags() -> list[str]:
    result = subprocess.run(
        ["git", "tag", "--list", "v*"],
        capture_output=True,
        text=True,
        check=True,
        cwd=REPO,
    )
    return result.stdout.split()


def deploy_replaced(publish_result: str, jobs: list[dict[str, Any]]) -> bool:
    """Return True when `publish` succeeded and `deploy` was cancelled before it ran.

    `jobs` lists the current run attempt's jobs. A re-run of failed jobs leaves
    a `publish` that already succeeded out of that list, so the caller passes
    its result. GitHub cancels a waiting deploy when a newer one joins the
    `pages` concurrency group, and the newer deploy publishes the tip of
    `gh-pages`. A deploy that runs out of time also ends as cancelled, but it
    has steps.
    """
    deploy = next((job for job in jobs if job["name"] == "deploy"), None)
    return (
        publish_result == "success"
        and deploy is not None
        and deploy["conclusion"] == "cancelled"
        and not deploy["steps"]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("tag").add_argument("tag")
    commands.add_parser("prepare").add_argument("checkout", type=Path)
    assemble_parser = commands.add_parser("assemble")
    assemble_parser.add_argument("gh_pages", type=Path)
    assemble_parser.add_argument("out", type=Path)
    replaced_parser = commands.add_parser("replaced")
    replaced_parser.add_argument("publish_result")
    replaced_parser.add_argument("jobs", type=Path)
    args = parser.parse_args(argv)

    if args.command == "tag":
        for key, value in docs_version(args.tag, _release_tags()).items():
            print(f"{key}={value}")
    elif args.command == "prepare":
        print(prepare(args.checkout))
    elif args.command == "replaced":
        jobs = json.loads(args.jobs.read_text())["jobs"]
        replaced = deploy_replaced(args.publish_result, jobs)
        print(f"replaced={'true' if replaced else 'false'}")
    else:
        count = assemble(args.gh_pages, args.out)
        print(f"Wrote {count} root redirects", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
