"""Download the test maps that the nightly CI run builds on `main`."""

import json
import os
import shutil
import subprocess
import tempfile
import textwrap
from dataclasses import dataclass
from pathlib import Path

from protean.cli._test_maps import COVERAGE_MAP, READS_MAP, MapError, TestMaps

REPOSITORY = "proteanhq/protean"
ARTIFACT = "test-map"
_TIMEOUT = 300


class DownloadError(MapError):
    """The newest maps could not be downloaded."""


@dataclass(frozen=True)
class _Artifact:
    run_id: int
    revision: str


def newest_maps(repo: Path, map_dir: Path) -> TestMaps:
    """Return the maps in `map_dir`, replaced first when `main` has newer ones.

    Maps that were built at the artifact's commit or later stay, and so do maps that
    were built on the current branch. Without an artifact, the maps stay too.

    Raises:
        MapError: The download failed, or there are neither maps nor an artifact.
    """
    try:
        local = TestMaps(map_dir)
    except MapError:
        local = None
    newest = _newest_artifact()
    if newest is None:
        if local is None:
            raise DownloadError(
                f"{map_dir} holds no maps, and {REPOSITORY} has no {ARTIFACT} artifact"
            )
        return local
    if local is not None and not _is_older(repo, local.revision, newest.revision):
        return local
    try:
        return _download(newest, map_dir)
    except OSError as exc:
        raise DownloadError(f"writing the test maps to {map_dir} failed") from exc


def _newest_artifact() -> _Artifact | None:
    output = _gh(
        "api", f"repos/{REPOSITORY}/actions/artifacts?name={ARTIFACT}&per_page=100"
    )
    try:
        found = [
            (artifact["created_at"], _Artifact(run["id"], run["head_sha"]))
            for artifact in json.loads(output)["artifacts"]
            if not artifact["expired"]
            and (run := artifact["workflow_run"])["head_branch"] == "main"
            # A pull request from a fork can also have a branch named `main`.
            and run["head_repository_id"] == run["repository_id"]
        ]
        return max(found, key=lambda item: item[0])[1] if found else None
    except (KeyError, TypeError, ValueError) as exc:
        raise DownloadError("the artifact list of GitHub is unreadable") from exc


def _is_older(repo: Path, local: str, newest: str) -> bool:
    """Whether the newest artifact should replace the maps built at `local`."""
    if local == newest or contains(repo, local, newest):
        return False
    on_a_branch = contains(repo, "HEAD", local) and not contains(repo, newest, local)
    # A clone that has not fetched the newest commit cannot compare the two.
    return not (on_a_branch and has_commit(repo, newest))


def has_commit(repo: Path, revision: str) -> bool:
    """Whether the clone holds the commit."""
    cmd = ["git", "-C", str(repo), "cat-file", "-e", f"{revision}^{{commit}}"]
    return subprocess.run(cmd, capture_output=True, check=False).returncode == 0


def contains(repo: Path, revision: str, ancestor: str) -> bool:
    """Whether `ancestor` is in the history of `revision`."""
    cmd = ["git", "-C", str(repo), "merge-base", "--is-ancestor", ancestor, revision]
    return subprocess.run(cmd, capture_output=True, check=False).returncode == 0


def _download(artifact: _Artifact, map_dir: Path) -> TestMaps:
    with tempfile.TemporaryDirectory() as folder:
        _gh(
            *("run", "download", str(artifact.run_id)),
            *("--repo", REPOSITORY, "--name", ARTIFACT, "--dir", folder),
        )
        # Refuse an incomplete artifact before it replaces the maps.
        maps = TestMaps(Path(folder))
        map_dir.mkdir(parents=True, exist_ok=True)
        for name in (COVERAGE_MAP, READS_MAP):
            # Another command can read the maps while this one replaces them.
            partial = map_dir / f"{name}.{os.getpid()}"
            shutil.copyfile(Path(folder) / name, partial)
            partial.replace(map_dir / name)
    return maps


def _gh(*args: str) -> str:
    failed = "downloading the test maps failed"
    try:
        result = subprocess.run(
            ["gh", *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=_TIMEOUT,
            stdin=subprocess.DEVNULL,
        )
    except FileNotFoundError as exc:
        raise DownloadError(f"{failed}: gh is not installed") from exc
    except OSError as exc:
        raise DownloadError(f"{failed}: gh does not start") from exc
    except subprocess.TimeoutExpired as exc:
        raise DownloadError(f"{failed}: gh took over {_TIMEOUT} seconds") from exc
    if result.returncode != 0:
        error = textwrap.shorten(result.stderr, 300, placeholder=" [...]")
        raise DownloadError(f"{failed}: {error}")
    return result.stdout
