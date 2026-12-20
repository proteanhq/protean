"""The MCP server and other programmatic callers use ``create_project`` directly, so these tests call it without the CLI."""

import os
import tempfile

import pytest

from protean.scaffold import create_project
from tests.shared import isolated_filesystem, module_unavailable

pytestmark = [
    pytest.mark.no_test_domain,
    pytest.mark.usefixtures("no_git_call_per_rendered_file"),
]

PROJECT_NAME = "foobar"
ANSWERS = {"author_name": "John Doe", "author_email": "john@doe.com"}


def test_apply_creates_a_project_and_returns_its_paths():
    with isolated_filesystem() as output_folder:
        created = create_project(PROJECT_NAME, output_folder, ANSWERS, defaults=True)

        project_dir = os.path.join(output_folder, PROJECT_NAME)
        assert os.path.isfile(os.path.join(project_dir, "README.md"))
        assert os.path.isfile(
            os.path.join(project_dir, "src", PROJECT_NAME, "domain.py")
        )
        assert os.path.isfile(os.path.join(project_dir, ".protean", "project.json"))
        assert os.path.isfile(os.path.join(project_dir, "AGENTS.md"))

        assert created == sorted(created), "returned paths must be sorted"
        for expected in (
            "README.md",
            f"src/{PROJECT_NAME}/domain.py",
            ".protean/project.json",
            "AGENTS.md",
        ):
            assert expected in created


def test_dry_run_writes_nothing_and_returns_the_same_plan_as_apply():
    with isolated_filesystem() as output_folder:
        planned = create_project(
            PROJECT_NAME, output_folder, ANSWERS, dry_run=True, defaults=True
        )

        assert planned, "dry-run must return the planned files"
        assert planned == sorted(planned)
        for expected in ("README.md", ".protean/project.json", "AGENTS.md"):
            assert expected in planned
        assert os.listdir(output_folder) == []

    with isolated_filesystem() as output_folder:
        applied = create_project(PROJECT_NAME, output_folder, ANSWERS, defaults=True)
        assert planned == applied


def test_dry_run_on_nonempty_target_previews_without_touching_it():
    # A run without ``dry_run`` clears the target with ``force`` and raises without it.
    # A dry run does neither.
    for force in (False, True):
        with isolated_filesystem() as output_folder:
            project_dir = os.path.join(output_folder, PROJECT_NAME)
            os.makedirs(project_dir)
            sentinel = os.path.join(project_dir, "keep.txt")
            with open(sentinel, "w", encoding="utf-8") as handle:
                handle.write("precious")

            planned = create_project(
                PROJECT_NAME,
                output_folder,
                ANSWERS,
                dry_run=True,
                force=force,
                defaults=True,
            )

            assert "README.md" in planned, "preview must still return the plan"
            assert os.path.isfile(sentinel), "preview must not clear the target"
            with open(sentinel, encoding="utf-8") as handle:
                assert handle.read() == "precious"
            assert os.listdir(project_dir) == ["keep.txt"]


def test_dot_segment_names_are_rejected():
    # With ``force``, ``.`` would clear the output folder and ``..`` its parent.
    for bad_name in (".", ".."):
        with isolated_filesystem() as output_folder:
            sentinel = os.path.join(output_folder, "keep.txt")
            with open(sentinel, "w", encoding="utf-8") as handle:
                handle.write("precious")

            with pytest.raises(ValueError, match="Invalid project name"):
                create_project(bad_name, output_folder, ANSWERS, force=True)
            assert os.path.isfile(sentinel), "a rejected name must clear nothing"


def test_non_string_name_raises_value_error():
    with isolated_filesystem() as output_folder:
        with pytest.raises(ValueError, match="Invalid project name"):
            create_project(None, output_folder, ANSWERS)  # type: ignore[arg-type]


def test_invalid_name_raises_value_error_and_writes_nothing():
    with isolated_filesystem() as output_folder:
        with pytest.raises(ValueError, match="Invalid project name"):
            create_project("bad/name", output_folder, ANSWERS, defaults=True)
        assert os.listdir(output_folder) == []


def test_missing_output_folder_raises_file_not_found():
    with isolated_filesystem() as output_folder:
        missing = os.path.join(output_folder, "does-not-exist")
        with pytest.raises(FileNotFoundError, match="does not exist"):
            create_project(PROJECT_NAME, missing, ANSWERS, defaults=True)


def test_nonempty_target_needs_force():
    with isolated_filesystem() as output_folder:
        project_dir = os.path.join(output_folder, PROJECT_NAME)
        os.makedirs(project_dir)
        sentinel = os.path.join(project_dir, "keep.txt")
        with open(sentinel, "w", encoding="utf-8") as handle:
            handle.write("precious")
        # The subdirectory makes ``force`` remove a tree as well as a top-level file.
        stale_subdir = os.path.join(project_dir, "stale")
        os.makedirs(stale_subdir)
        with open(os.path.join(stale_subdir, "old.py"), "w", encoding="utf-8") as h:
            h.write("stale")

        with pytest.raises(FileExistsError, match="is not empty"):
            create_project(PROJECT_NAME, output_folder, ANSWERS, defaults=True)
        assert os.path.isfile(sentinel), "target must be untouched without force"

        create_project(PROJECT_NAME, output_folder, ANSWERS, force=True, defaults=True)
        assert not os.path.exists(sentinel), "force must clear the pre-existing file"
        assert not os.path.exists(stale_subdir), "force must clear pre-existing subdirs"
        assert os.path.isfile(os.path.join(project_dir, "README.md"))


def test_a_dx_render_failure_leaves_the_target_untouched(monkeypatch):
    # The dx baseline renders before ``force`` clears the target. A failed render in
    # the write step would leave the user with no files and no dx-managed project. By
    # then ``force`` has cleared the directory and copier has written into it.
    def _boom(_version):
        raise ValueError("No renderer for required dx target(s): AGENTS.md")

    monkeypatch.setattr("protean.dx.renderers.baseline_managed_files", _boom)

    with isolated_filesystem() as output_folder:
        project_dir = os.path.join(output_folder, PROJECT_NAME)
        os.makedirs(project_dir)
        sentinel = os.path.join(project_dir, "keep.txt")
        with open(sentinel, "w", encoding="utf-8") as handle:
            handle.write("precious")

        with pytest.raises(ValueError, match="No renderer for required dx target"):
            create_project(
                PROJECT_NAME, output_folder, ANSWERS, force=True, defaults=True
            )

        assert os.path.isfile(sentinel), "the target must not be cleared"
        assert os.listdir(project_dir) == ["keep.txt"], "nothing may be rendered"


def test_non_directory_target_needs_force():
    # Copier renders into a directory, so a file or link at the target path would
    # fail inside copier with NotADirectoryError.
    with isolated_filesystem() as output_folder:
        target = os.path.join(output_folder, PROJECT_NAME)
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("i am a file")

        with pytest.raises(FileExistsError, match="not a directory"):
            create_project(PROJECT_NAME, output_folder, ANSWERS, defaults=True)
        assert os.path.isfile(target), "the file must be untouched without force"

        create_project(PROJECT_NAME, output_folder, ANSWERS, force=True, defaults=True)
        assert os.path.isfile(os.path.join(target, "README.md"))

    # ``os.path.exists`` is False for a broken symlink, and the link still blocks
    # copier. The link points inside the output folder. The check that refuses a
    # target resolving outside the folder then lets it through.
    with isolated_filesystem() as output_folder:
        target = os.path.join(output_folder, PROJECT_NAME)
        os.symlink(os.path.join(output_folder, "nowhere"), target)

        with pytest.raises(FileExistsError, match="not a directory"):
            create_project(PROJECT_NAME, output_folder, ANSWERS, defaults=True)
        assert os.path.islink(target), "the dangling link must survive without force"

        create_project(PROJECT_NAME, output_folder, ANSWERS, force=True, defaults=True)
        assert os.path.isfile(os.path.join(target, "README.md"))


def test_symlinked_target_outside_the_output_folder_is_refused():
    # ``os.path``, ``shutil`` and copier follow symlinks. Without this check, ``force``
    # would delete wherever the link points, and the render would write there.
    with isolated_filesystem() as workspace:
        output_folder = os.path.join(workspace, "out")
        outside = os.path.join(workspace, "outside")
        os.makedirs(output_folder)
        os.makedirs(outside)
        sentinel = os.path.join(outside, "keep.txt")
        with open(sentinel, "w", encoding="utf-8") as handle:
            handle.write("precious")
        os.symlink(outside, os.path.join(output_folder, PROJECT_NAME))

        for dry_run in (False, True):
            with pytest.raises(ValueError, match="resolves outside output folder"):
                create_project(
                    PROJECT_NAME,
                    output_folder,
                    ANSWERS,
                    dry_run=dry_run,
                    force=True,
                    defaults=True,
                )

        assert os.path.isfile(sentinel), "the linked-to directory must be untouched"
        with open(sentinel, encoding="utf-8") as handle:
            assert handle.read() == "precious"


def test_symlinked_target_is_allowed_only_when_it_resolves_directly_inside():
    # For a link to a sibling, the clear and the render stay inside the output folder.
    # The check compares the target's resolved parent with the resolved output folder,
    # so a link deeper into the output folder fails too.
    with isolated_filesystem() as workspace:
        output_folder = os.path.join(workspace, "out")
        sibling = os.path.join(output_folder, "sibling")
        nested = os.path.join(output_folder, "nested", "deep")
        os.makedirs(sibling)
        os.makedirs(nested)

        os.symlink(sibling, os.path.join(output_folder, PROJECT_NAME))
        create_project(PROJECT_NAME, output_folder, ANSWERS, defaults=True)
        assert os.path.isfile(os.path.join(sibling, "README.md"))

        os.remove(os.path.join(output_folder, PROJECT_NAME))
        os.symlink(nested, os.path.join(output_folder, PROJECT_NAME))
        with pytest.raises(ValueError, match="resolves outside output folder"):
            create_project(PROJECT_NAME, output_folder, ANSWERS, defaults=True)
        assert not os.path.exists(os.path.join(nested, "README.md"))


def test_copier_absent_raises_import_error_before_clearing():
    with isolated_filesystem() as output_folder:
        project_dir = os.path.join(output_folder, PROJECT_NAME)
        os.makedirs(project_dir)
        sentinel = os.path.join(project_dir, "keep.txt")
        with open(sentinel, "w", encoding="utf-8") as handle:
            handle.write("precious")

        with module_unavailable("copier"):
            with pytest.raises(ImportError):
                create_project(
                    PROJECT_NAME, output_folder, ANSWERS, force=True, defaults=True
                )

        assert os.path.isfile(sentinel), "guard must fire before clearing the target"
        with open(sentinel, encoding="utf-8") as handle:
            assert handle.read() == "precious"


def test_dry_run_does_not_log_the_temp_render(capsys):
    # Copier logs a ``create <path>`` line per file. A dry run renders into a temp
    # directory and removes it before the call returns. The log would then name paths
    # that do not exist.
    with isolated_filesystem() as output_folder:
        create_project(
            PROJECT_NAME, output_folder, ANSWERS, dry_run=True, defaults=True
        )

    captured = capsys.readouterr()
    assert "create" not in captured.out + captured.err
    assert tempfile.gettempdir() not in captured.out + captured.err
