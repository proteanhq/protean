import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from protean.cli import app
from tests.shared import isolated_filesystem, module_unavailable

pytestmark = pytest.mark.usefixtures("no_git_call_per_rendered_file")

runner = CliRunner()

PROJECT_NAME = "foobar"


def test_new_without_scaffold_extra_reports_actionable_error():
    with module_unavailable("copier"):
        result = runner.invoke(app, ["new", PROJECT_NAME])

    assert result.exit_code == 1
    assert "copier" in result.output
    assert 'pip install "protean[scaffold]"' in result.output


def test_new_aborts_before_clearing_directory_when_copier_absent():
    with isolated_filesystem() as output_dir:
        project_dir = os.path.join(output_dir, PROJECT_NAME)
        os.makedirs(project_dir)
        sentinel = Path(project_dir) / "keep.txt"
        sentinel.write_text("precious", encoding="utf-8")

        with module_unavailable("copier"):
            result = runner.invoke(
                app, ["new", PROJECT_NAME, "-o", output_dir, "--force"]
            )

        assert result.exit_code == 1
        assert 'pip install "protean[scaffold]"' in result.output
        assert sentinel.is_file(), "target directory was cleared before the guard fired"
        assert sentinel.read_text(encoding="utf-8") == "precious"


class TestGenerator:
    def test_successful_project_generation(self):
        with isolated_filesystem() as current_dir:
            with isolated_filesystem() as project_dir:
                args = [
                    "new",
                    PROJECT_NAME,
                    "-o",
                    project_dir,
                    "--defaults",
                    "--skip-setup",
                    "-d",
                    "author_name=John Doe",
                    "-d",
                    "author_email=john@doe.com",
                ]

                os.chdir(current_dir)

                result = runner.invoke(app, args)

                assert result.exit_code == 0

                assert len(os.listdir(project_dir)) > 0
                assert os.path.isfile(f"{project_dir}/{PROJECT_NAME}/README.md")
                with open(f"{project_dir}/{PROJECT_NAME}/README.md") as f:
                    assert f.readline() == "# foobar\n"

    def test_output_directory_is_current_directory_if_not_specified(self):
        with isolated_filesystem() as current_dir, isolated_filesystem():
            args = [
                "new",
                "foobar",
                "--defaults",
                "--skip-setup",
                "-d",
                "author_name=John Doe",
                "-d",
                "author_email=john@doe.com",
            ]

            os.chdir(current_dir)

            result = runner.invoke(app, args)

            assert result.exit_code == 0

            assert len(os.listdir(current_dir)) > 0
            assert os.path.isfile(f"{current_dir}/{PROJECT_NAME}/README.md")

    def test_dry_run_project_generation(self):
        with isolated_filesystem() as project_dir:
            args = [
                "new",
                "foobar",
                "--dry-run",
                "--defaults",
                "-d",
                "author_name=John Doe",
                "-d",
                "author_email=john@doe.com",
            ]
            result = runner.invoke(app, args)

            assert result.exit_code == 0

            assert len(os.listdir(project_dir)) == 0

    def test_pretend_is_no_longer_accepted(self):
        with isolated_filesystem() as project_dir:
            result = runner.invoke(app, ["new", "foobar", "--pretend", "--defaults"])

            assert result.exit_code == 2
            assert len(os.listdir(project_dir)) == 0

    def test_invalid_output_folder_throws_error(self):
        args = ["new", PROJECT_NAME, "-o", "baz"]
        result = runner.invoke(app, args)

        assert result.exit_code == 1
        assert isinstance(result.exception, FileNotFoundError)
        assert result.exception.args[0] == 'Output folder "baz" does not exist'

    def test_nonempty_output_folder_throws_error(self):
        with isolated_filesystem() as project_dir:
            os.makedirs(f"{project_dir}/{PROJECT_NAME}")
            Path(f"{project_dir}/{PROJECT_NAME}/file.txt").touch()

            args = ["new", PROJECT_NAME, "-o", project_dir]
            result = runner.invoke(app, args)

            assert result.exit_code == 1
            assert isinstance(result.exception, FileExistsError)
            assert result.exception.args[0] == (
                f'Folder "{PROJECT_NAME}" is not empty. Use --force to overwrite.'
            )

    def test_nonempty_output_folder_can_be_overwritten_explicitly(self):
        with isolated_filesystem() as project_dir:
            os.makedirs(f"{project_dir}/{PROJECT_NAME}")

            temp_file = f"{project_dir}/{PROJECT_NAME}/file.txt"
            Path(temp_file).touch()

            args = [
                "new",
                "foobar",
                "-o",
                project_dir,
                "--force",
                "--defaults",
                "--skip-setup",
                "-d",
                "author_name=John Doe",
                "-d",
                "author_email=john@doe.com",
            ]
            result = runner.invoke(app, args)

            assert result.exit_code == 0
            assert result.exception is None
            assert os.path.isfile(f"{project_dir}/{PROJECT_NAME}/README.md")
            assert not os.path.exists(temp_file), "File should not exist"

    def test_project_generation_in_unwritable_directory(self):
        with isolated_filesystem() as project_dir:
            os.chmod(project_dir, 0o400)

            args = ["new", "unwritable_project", "-o", project_dir]
            result = runner.invoke(app, args)

            # Restore write access before the asserts, so cleanup runs when one fails.
            os.chmod(project_dir, 0o700)

            assert result.exit_code != 0
            assert result.exception.args[1] == "Permission denied"

    @pytest.mark.parametrize(
        "invalid_project_name",
        [
            "project<name",
            "project>name",
            "project:name",
            'project"name',
            "project/name",
            "project\\name",
            "project|name",
            "project?name",
            "project*name",
            "project name",
            "project\nname",
            "project\tname",
        ],
    )
    def test_project_generation_with_invalid_names(self, invalid_project_name):
        with isolated_filesystem():
            args = ["new", invalid_project_name]
            result = runner.invoke(app, args)
            assert result.exit_code != 0
            assert result.exception.args[0] == "Invalid project name"

    def test_supplying_data(self):
        with isolated_filesystem() as project_dir:
            args = [
                "new",
                PROJECT_NAME,
                "-o",
                project_dir,
                "--data",
                "author_name=John Doe",
                "--data",
                "author_email=john@doe.com",
            ]
            result = runner.invoke(app, args)
            assert result.exit_code != 0
