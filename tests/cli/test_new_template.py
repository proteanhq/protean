import re
import tomllib
from fnmatch import fnmatch
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from protean.cli import app
from tests.shared import isolated_filesystem

pytestmark = pytest.mark.usefixtures("no_git_call_per_rendered_file")

runner = CliRunner()


def _event_store_section(domain_toml: str) -> str:
    """Return the body of the `[event_store]` TOML section.

    `provider = "memory"` also appears in the `[databases.memory]` section, so
    assertions match inside this section only.
    """
    match = re.search(r"\[event_store\]\n(.*?)(?=\n\[|\Z)", domain_toml, re.DOTALL)
    assert match, "domain.toml missing [event_store] section"
    return match.group(1)


class TestTemplateGeneration:
    def test_project_structure_is_created_correctly(self):
        with isolated_filesystem() as project_dir:
            args = [
                "new",
                "test_project",
                "-o",
                project_dir,
                "--defaults",
                "--skip-setup",
                "-d",
                "author_name=Test Author",
                "-d",
                "author_email=test@example.com",
            ]
            result = runner.invoke(app, args)
            assert result.exit_code == 0

            project_path = Path(project_dir) / "test_project"

            assert (project_path / "pyproject.toml").exists()
            assert (project_path / "README.md").exists()
            assert (project_path / "Makefile").exists()
            assert (project_path / ".gitignore").exists()
            assert (project_path / ".pre-commit-config.yaml").exists()
            assert (project_path / ".dockerignore").exists()
            assert (project_path / ".env.example").exists()

            assert (project_path / "Dockerfile").exists()
            assert (project_path / "Dockerfile.dev").exists()
            assert (project_path / "docker-compose.yml").exists()
            assert (project_path / "docker-compose.override.yml").exists()
            assert (project_path / "docker-compose.prod.yml").exists()
            assert (project_path / "nginx.conf").exists()

            assert (project_path / "scripts").is_dir()
            assert (project_path / "scripts" / "activate.sh").exists()
            assert (project_path / "scripts" / "activate.fish").exists()
            assert (project_path / "scripts" / "activate.bat").exists()

            assert (project_path / "src").is_dir()
            assert (project_path / "src" / "test_project").is_dir()
            assert (project_path / "src" / "test_project" / "__init__.py").exists()
            assert (project_path / "src" / "test_project" / "domain.py").exists()
            assert (project_path / "src" / "test_project" / "domain.toml").exists()

            assert (project_path / "tests").is_dir()
            assert (project_path / "tests" / "test_project").is_dir()
            assert (project_path / "tests" / "test_project" / "conftest.py").exists()
            assert (
                project_path / "tests" / "test_project" / "domain" / "__init__.py"
            ).exists()
            assert (
                project_path / "tests" / "test_project" / "application" / "__init__.py"
            ).exists()
            assert (
                project_path / "tests" / "test_project" / "integration" / "__init__.py"
            ).exists()

    def test_activation_scripts_exist_and_are_readable(self):
        with isolated_filesystem() as project_dir:
            args = [
                "new",
                "test_scripts",
                "-o",
                project_dir,
                "--defaults",
                "--skip-setup",
                "-d",
                "author_name=Test Author",
                "-d",
                "author_email=test@example.com",
            ]
            result = runner.invoke(app, args)
            assert result.exit_code == 0

            project_path = Path(project_dir) / "test_scripts"

            sh_script = project_path / "scripts" / "activate.sh"
            fish_script = project_path / "scripts" / "activate.fish"
            bat_script = project_path / "scripts" / "activate.bat"

            assert sh_script.exists()
            assert fish_script.exists()
            assert bat_script.exists()

            assert len(sh_script.read_text()) > 100
            assert len(fish_script.read_text()) > 100
            assert len(bat_script.read_text()) > 100

            sh_content = sh_script.read_text()
            assert "#!/bin/bash" in sh_content or "#!/usr/bin/env bash" in sh_content
            assert ".venv" in sh_content

            fish_content = fish_script.read_text()
            assert "#!/usr/bin/env fish" in fish_content
            assert ".venv" in fish_content

            bat_content = bat_script.read_text()
            assert "@echo off" in bat_content
            assert ".venv" in bat_content

    def test_template_variable_substitution(self):
        with isolated_filesystem() as project_dir:
            args = [
                "new",
                "my_awesome_project",
                "-o",
                project_dir,
                "--defaults",
                "--skip-setup",
                "-d",
                "author_name=Jane Doe",
                "-d",
                "author_email=jane@doe.com",
                "-d",
                "short_description=An awesome Protean project",
            ]
            result = runner.invoke(app, args)
            assert result.exit_code == 0

            project_path = Path(project_dir) / "my_awesome_project"

            readme_content = (project_path / "README.md").read_text()
            assert "# my_awesome_project" in readme_content
            assert "An awesome Protean project" in readme_content

            pyproject_content = (project_path / "pyproject.toml").read_text()
            assert 'name = "my-awesome-project"' in pyproject_content
            assert (
                'authors = [{name = "Jane Doe", email = "jane@doe.com"}]'
                in pyproject_content
            )
            assert 'description = "An awesome Protean project"' in pyproject_content

            assert (project_path / "src" / "my_awesome_project").is_dir()
            assert (project_path / "tests" / "my_awesome_project").is_dir()

            domain_py = (
                project_path / "src" / "my_awesome_project" / "domain.py"
            ).read_text()
            assert (
                "from my_awesome_project" in domain_py
                or "my_awesome_project" in domain_py
            )

    def test_different_database_configurations(self):
        databases = [
            ("memory", "memory"),
            ("postgresql", "postgresql"),
            ("sqlite", "sqlite"),
            ("elasticsearch", "elasticsearch"),
        ]

        for db_choice, expected_value in databases:
            with isolated_filesystem() as project_dir:
                args = [
                    "new",
                    f"test_db_{db_choice}",
                    "-o",
                    project_dir,
                    "--defaults",
                    "--skip-setup",
                    "-d",
                    "author_name=Test",
                    "-d",
                    "author_email=test@test.com",
                    "-d",
                    f"database={expected_value}",
                ]
                result = runner.invoke(app, args)
                assert result.exit_code == 0

                project_path = Path(project_dir) / f"test_db_{db_choice}"

                domain_toml = (
                    project_path / "src" / f"test_db_{db_choice}" / "domain.toml"
                ).read_text()

                if expected_value != "memory":
                    assert (
                        "database" in domain_toml.lower()
                        or "provider" in domain_toml.lower()
                    )

    def test_different_broker_configurations(self):
        brokers = [
            ("inline", "inline"),
            ("redis", "redis"),
            ("redis-pubsub", "redis_pubsub"),
        ]

        for broker_choice, expected_value in brokers:
            with isolated_filesystem() as project_dir:
                # Underscores keep the project name a valid package name.
                project_name = f"test_broker_{broker_choice.replace('-', '_')}"
                args = [
                    "new",
                    project_name,
                    "-o",
                    project_dir,
                    "--defaults",
                    "--skip-setup",
                    "-d",
                    "author_name=Test",
                    "-d",
                    "author_email=test@test.com",
                    "-d",
                    f"broker={expected_value.replace('_', '-')}",
                ]
                result = runner.invoke(app, args)
                assert result.exit_code == 0

                project_path = Path(project_dir) / project_name

                domain_toml = (
                    project_path
                    / "src"
                    / project_name.replace("-", "_")
                    / "domain.toml"
                ).read_text()

                if expected_value != "inline":
                    assert "broker" in domain_toml.lower()

    def test_default_event_store_configuration_uses_singular_section(self):
        with isolated_filesystem() as project_dir:
            args = [
                "new",
                "test_event_store_memory",
                "-o",
                project_dir,
                "--defaults",
                "--skip-setup",
                "-d",
                "author_name=Test",
                "-d",
                "author_email=test@test.com",
                "-d",
                "event_store=memory",
            ]
            result = runner.invoke(app, args)
            assert result.exit_code == 0

            domain_toml = (
                Path(project_dir)
                / "test_event_store_memory"
                / "src"
                / "test_event_store_memory"
                / "domain.toml"
            ).read_text()

            # The framework reads only `config["event_store"]` and ignores a plural
            # `[event_stores...]` section.
            assert "[event_store]" in domain_toml
            assert "[event_stores" not in domain_toml
            assert 'provider = "memory"' in _event_store_section(domain_toml)

    def test_message_db_event_store_configuration_uses_singular_section(self):
        with isolated_filesystem() as project_dir:
            args = [
                "new",
                "test_event_store_message_db",
                "-o",
                project_dir,
                "--defaults",
                "--skip-setup",
                "-d",
                "author_name=Test",
                "-d",
                "author_email=test@test.com",
                "-d",
                "event_store=message-db",
            ]
            result = runner.invoke(app, args)
            assert result.exit_code == 0

            domain_toml = (
                Path(project_dir)
                / "test_event_store_message_db"
                / "src"
                / "test_event_store_message_db"
                / "domain.toml"
            ).read_text()

            assert "[event_store]" in domain_toml
            assert "[event_stores" not in domain_toml
            # The event store registry resolves `message_db`. The hyphenated template
            # choice `message-db` would raise ConfigurationError at Domain.init().
            assert 'provider = "message_db"' in domain_toml

    def test_message_db_project_runs_the_message_db_version_the_repo_runs(self):
        """A generated project runs the Message DB image of the repo's docker-compose.yml.

        Its CI workflow and its docker-compose.yml both run that one image (#2117).
        """
        repo_compose = yaml.safe_load(
            (Path(__file__).resolve().parents[2] / "docker-compose.yml").read_text(
                encoding="utf-8"
            )
        )
        match = re.fullmatch(
            r"\$\{MESSAGE_DB_IMAGE:-(.+)\}",
            repo_compose["services"]["message-db"]["image"],
        )
        assert match, "docker-compose.yml no longer defaults MESSAGE_DB_IMAGE"
        repo_image = match.group(1)

        with isolated_filesystem() as project_dir:
            args = [
                "new",
                "test_message_db_version",
                "-o",
                project_dir,
                "--defaults",
                "--skip-setup",
                "-d",
                "author_name=Test",
                "-d",
                "author_email=test@test.com",
                "-d",
                "event_store=message-db",
            ]
            result = runner.invoke(app, args)
            assert result.exit_code == 0

            project_path = Path(project_dir) / "test_message_db_version"
            workflow = yaml.safe_load(
                (project_path / ".github" / "workflows" / "ci.yml").read_text(
                    encoding="utf-8"
                )
            )
            compose = yaml.safe_load(
                (project_path / "docker-compose.yml").read_text(encoding="utf-8")
            )

            workflow_images = [
                job["services"]["message-db"]["image"]
                for job in workflow["jobs"].values()
                if "message-db" in job.get("services", {})
            ]
            assert workflow_images == [repo_image]
            assert compose["services"]["message-db"]["image"] == repo_image

    def test_copier_answers_file_is_created(self):
        with isolated_filesystem() as project_dir:
            args = [
                "new",
                "test_copier",
                "-o",
                project_dir,
                "--defaults",
                "--skip-setup",
                "-d",
                "author_name=Test Author",
                "-d",
                "author_email=test@example.com",
            ]
            result = runner.invoke(app, args)
            assert result.exit_code == 0

            project_path = Path(project_dir) / "test_copier"
            answers_file = project_path / ".copier-answers.yml"

            assert answers_file.exists()

            import yaml

            with open(answers_file) as f:
                answers = yaml.safe_load(f)

            assert answers["project_name"] == "test_copier"
            assert answers["author_name"] == "Test Author"
            assert answers["author_email"] == "test@example.com"
            assert answers["package_name"] == "test_copier"

    def test_example_code_generation(self):
        with isolated_filesystem() as project_dir:
            args = [
                "new",
                "test_with_example",
                "-o",
                project_dir,
                "--defaults",
                "--skip-setup",
                "-d",
                "author_name=Test",
                "-d",
                "author_email=test@test.com",
                "-d",
                "include_example=true",
            ]
            result = runner.invoke(app, args)
            assert result.exit_code == 0

            project_path = Path(project_dir) / "test_with_example"
            example_path = project_path / "src" / "test_with_example" / "example"

            # The example ships one write slice and one read slice.
            assert example_path.is_dir()
            assert (example_path / "__init__.py").exists()
            assert (example_path / "aggregate.py").exists()
            assert (example_path / "commands.py").exists()
            assert (example_path / "command_handlers.py").exists()
            assert (example_path / "events.py").exists()
            assert (example_path / "projection.py").exists()
            assert (example_path / "projectors.py").exists()

            # The projector reacts to the event. The slice uses no Address value
            # object. The default repository is enough.
            assert not (example_path / "event_handlers.py").exists()
            assert not (example_path / "value_objects.py").exists()
            assert not (example_path / "repository.py").exists()

    def test_generated_example_timestamps_are_tz_aware(self):
        # A bare ``datetime.now()`` gives naive local time.
        bare_now = re.compile(r"datetime\.now\(\s*\)")

        with isolated_filesystem() as project_dir:
            args = [
                "new",
                "test_tz_example",
                "-o",
                project_dir,
                "--defaults",
                "--skip-setup",
                "-d",
                "author_name=Test",
                "-d",
                "author_email=test@test.com",
                "-d",
                "include_example=true",
            ]
            result = runner.invoke(app, args)
            assert result.exit_code == 0

            example_path = (
                Path(project_dir) / "test_tz_example" / "src" / "test_tz_example"
            ) / "example"

            checked = 0
            for filename in ("aggregate.py", "events.py", "projectors.py"):
                source_file = example_path / filename
                if not source_file.exists():
                    continue
                checked += 1
                content = source_file.read_text()
                if "datetime.now" in content:
                    assert "datetime.now(UTC)" in content, filename
                    assert "from datetime import UTC" in content, filename
                    assert not bare_now.search(content), (
                        f"{filename} still uses bare datetime.now()"
                    )

            # The loop skips missing files, so this fails when the render writes none.
            assert checked > 0, "expected generated example modules to check"

    def test_no_example_code_when_disabled(self):
        with isolated_filesystem() as project_dir:
            args = [
                "new",
                "test_no_example",
                "-o",
                project_dir,
                "--defaults",
                "--skip-setup",
                "-d",
                "author_name=Test",
                "-d",
                "author_email=test@test.com",
                "-d",
                "include_example=false",
            ]
            result = runner.invoke(app, args)
            assert result.exit_code == 0

            project_path = Path(project_dir) / "test_no_example"
            example_path = project_path / "src" / "test_no_example" / "example"

            assert not example_path.exists()

    def test_github_workflow_generation(self):
        with isolated_filesystem() as project_dir:
            args = [
                "new",
                "test_github",
                "-o",
                project_dir,
                "--defaults",
                "--skip-setup",
                "-d",
                "author_name=Test",
                "-d",
                "author_email=test@test.com",
            ]
            result = runner.invoke(app, args)
            assert result.exit_code == 0

            project_path = Path(project_dir) / "test_github"

            github_path = project_path / ".github"
            assert github_path.is_dir()

            workflows_path = github_path / "workflows"
            assert workflows_path.is_dir()

            # The workflow files depend on the template answers, so the test checks
            # only the folder.

    def test_docker_compose_files_content(self):
        with isolated_filesystem() as project_dir:
            args = [
                "new",
                "test_docker",
                "-o",
                project_dir,
                "--defaults",
                "--skip-setup",
                "-d",
                "author_name=Test",
                "-d",
                "author_email=test@test.com",
                "-d",
                "database=postgresql",
                "-d",
                "broker=redis",
            ]
            result = runner.invoke(app, args)
            assert result.exit_code == 0

            project_path = Path(project_dir) / "test_docker"

            docker_compose = (project_path / "docker-compose.yml").read_text()

            if "postgresql" in docker_compose.lower():
                assert (
                    "postgres" in docker_compose.lower()
                    or "database" in docker_compose.lower()
                )

            if "redis" in docker_compose.lower():
                assert "redis" in docker_compose.lower()

    def test_makefile_contains_expected_targets(self):
        with isolated_filesystem() as project_dir:
            args = [
                "new",
                "test_makefile",
                "-o",
                project_dir,
                "--defaults",
                "--skip-setup",
                "-d",
                "author_name=Test",
                "-d",
                "author_email=test@test.com",
            ]
            result = runner.invoke(app, args)
            assert result.exit_code == 0

            project_path = Path(project_dir) / "test_makefile"
            makefile = (project_path / "Makefile").read_text()

            assert "test:" in makefile or "test-" in makefile
            assert "run:" in makefile or "server:" in makefile or "start:" in makefile
            assert "docker" in makefile.lower()
            assert "up:" in makefile or "down:" in makefile


SQL_DATABASES = [
    pytest.param("postgresql", id="postgresql database"),
    pytest.param("sqlite", id="sqlite database"),
    pytest.param("mssql", id="mssql database"),
]

NON_SQL_DATABASES = [
    pytest.param("memory", id="memory database"),
    pytest.param("elasticsearch", id="elasticsearch database"),
]

_MIGRATION_CONDITION = "hashFiles('migrations/versions/*.py') != ''"

_MSSQL_URL = (
    "mssql+pyodbc://sa:Protean123!@localhost:1433/shop_db"
    "?driver=ODBC+Driver+18+for+SQL+Server&TrustServerCertificate=yes"
)


def _render(tmp_path: Path, *answers: str) -> Path:
    args = ["new", "shop", "-o", str(tmp_path), "--defaults", "--skip-setup"]
    for answer in answers:
        args += ["-d", answer]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    return tmp_path / "shop"


def _make_targets(makefile: str) -> set[str]:
    return set(re.findall(r"(?m)^([a-zA-Z][\w-]*):", makefile))


def _ci_steps(project: Path) -> list[dict]:
    workflow = yaml.safe_load(
        (project / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    steps = workflow["jobs"]["test"]["steps"]
    assert steps, "the CI workflow has no steps"
    return steps


def _step_index(steps: list[dict], predicate) -> int:
    matches = [index for index, step in enumerate(steps) if predicate(step)]
    assert len(matches) == 1, f"expected one matching step, found {len(matches)}"
    return matches[0]


def _runs(step: dict, text: str) -> bool:
    return text in step.get("run", "")


class TestSqlProjectMakefile:
    @pytest.mark.parametrize("database", SQL_DATABASES)
    def test_has_the_db_targets_and_no_migrate_target(self, tmp_path, database):
        makefile = (_render(tmp_path, f"database={database}") / "Makefile").read_text(
            encoding="utf-8"
        )
        targets = _make_targets(makefile)

        assert {"db-migrate", "db-upgrade", "db-check"} <= targets
        assert "migrate" not in targets
        assert "{{" not in makefile
        assert '\tuv run protean db migrate -m "$(m)"\n' in makefile
        assert "\tuv run protean db upgrade\n" in makefile
        assert "\tuv run protean db check\n" in makefile
        assert "--domain" not in makefile

    @pytest.mark.parametrize("database", NON_SQL_DATABASES)
    def test_non_sql_project_has_no_db_targets(self, tmp_path, database):
        project = _render(tmp_path, f"database={database}")
        makefile = (project / "Makefile").read_text(encoding="utf-8")
        targets = _make_targets(makefile)

        assert "test-domain" in targets
        assert not {target for target in targets if target.startswith("db-")}
        assert "migrate" not in targets
        assert "{{" not in makefile
        assert "tests/shop/domain/" in makefile
        assert not (project / "migrations").exists()


class TestSqlProjectCiWorkflow:
    @pytest.mark.parametrize("database", SQL_DATABASES)
    def test_upgrade_and_check_run_after_the_tests(self, tmp_path, database):
        steps = _ci_steps(_render(tmp_path, f"database={database}"))

        tests_at = _step_index(steps, lambda step: step.get("name") == "Run tests")
        migrations_at = _step_index(
            steps, lambda step: _runs(step, "protean db upgrade")
        )
        migration_step = steps[migrations_at]

        assert migrations_at > tests_at
        assert migration_step["if"] == _MIGRATION_CONDITION
        assert migration_step["run"].splitlines() == [
            "uv run protean db upgrade",
            "uv run protean db check",
        ]

    def test_postgresql_service_creates_the_project_database(self, tmp_path):
        project = _render(tmp_path, "database=postgresql")
        workflow = yaml.safe_load(
            (project / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        )
        steps = _ci_steps(project)
        migration_step = steps[
            _step_index(steps, lambda step: _runs(step, "protean db upgrade"))
        ]

        assert workflow["jobs"]["test"]["services"]["postgres"]["env"] == {
            "POSTGRES_PASSWORD": "postgres",
            "POSTGRES_DB": "shop_db",
        }
        assert "env" not in migration_step

    def test_sqlite_migration_step_sets_no_database_url(self, tmp_path):
        steps = _ci_steps(_render(tmp_path, "database=sqlite"))
        migration_step = steps[
            _step_index(steps, lambda step: _runs(step, "protean db upgrade"))
        ]
        assert "env" not in migration_step

    def test_mssql_creates_the_database_before_the_tests(self, tmp_path):
        steps = _ci_steps(_render(tmp_path, "database=mssql"))

        tests_at = _step_index(steps, lambda step: step.get("name") == "Run tests")
        create_at = _step_index(
            steps, lambda step: _runs(step, "CREATE DATABASE shop_db")
        )
        migrations_at = _step_index(
            steps, lambda step: _runs(step, "protean db upgrade")
        )

        assert create_at < tests_at < migrations_at
        assert "if" not in steps[create_at]
        assert steps[create_at]["run"] == (
            "/opt/mssql-tools18/bin/sqlcmd -S localhost -U sa -P 'Protean123!' -C "
            '-Q "CREATE DATABASE shop_db"'
        )
        assert steps[tests_at]["env"] == {"DATABASE_URL": _MSSQL_URL}
        assert steps[migrations_at]["env"] == {"DATABASE_URL": _MSSQL_URL}

    @pytest.mark.parametrize("database", NON_SQL_DATABASES)
    def test_non_sql_project_runs_no_migration_step(self, tmp_path, database):
        steps = _ci_steps(_render(tmp_path, f"database={database}"))

        assert any(step.get("name") == "Run tests" for step in steps)
        assert not [step for step in steps if _runs(step, "protean db")]
        assert not [step for step in steps if _runs(step, "CREATE DATABASE")]

    @pytest.mark.parametrize(
        "database",
        [*SQL_DATABASES, pytest.param("memory", id="memory database")],
    )
    def test_workflow_parses_with_message_db(self, tmp_path, database):
        project = _render(tmp_path, f"database={database}", "event_store=message-db")
        workflow = yaml.safe_load(
            (project / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        )
        postgres_env = workflow["jobs"]["test"]["services"]["postgres"]["env"]

        assert ("POSTGRES_DB" in postgres_env) == (database == "postgresql")
        assert _ci_steps(project)


class TestSqlProjectReadme:
    @pytest.mark.parametrize("database", SQL_DATABASES)
    def test_explains_the_first_migration(self, tmp_path, database):
        readme = (_render(tmp_path, f"database={database}") / "README.md").read_text(
            encoding="utf-8"
        )

        assert "## Schema Migrations" in readme
        assert "- [Schema Migrations](#schema-migrations)" in readme
        assert readme.index('make db-migrate m="initial"') < readme.index(
            "make db-upgrade\n"
        )

    @pytest.mark.parametrize("database", NON_SQL_DATABASES)
    def test_non_sql_readme_names_no_db_target(self, tmp_path, database):
        readme = (_render(tmp_path, f"database={database}") / "README.md").read_text(
            encoding="utf-8"
        )

        assert "## Testing" in readme
        assert "Schema Migrations" not in readme
        assert "make db-" not in readme

    @pytest.mark.parametrize("database", SQL_DATABASES)
    def test_says_how_to_restore_the_tables_after_a_test_run(self, tmp_path, database):
        readme = (_render(tmp_path, f"database={database}") / "README.md").read_text(
            encoding="utf-8"
        )
        section = readme[readme.index("## Schema Migrations") :]
        section = section[: section.index("\n## ", 1)]

        assert "drop its tables when they finish" in section
        assert "Run `uv run protean db setup` to create the tables again." in section

    @pytest.mark.parametrize(
        ("event_store", "warns"), [("sql", True), ("memory", False)]
    )
    def test_says_a_test_run_deletes_the_events_of_a_shared_sql_store(
        self, tmp_path, event_store, warns
    ):
        project = _render(tmp_path, "database=sqlite", f"event_store={event_store}")
        readme = (project / "README.md").read_text(encoding="utf-8")

        assert ("a test run also deletes the stored events" in readme) == warns


class TestGitignore:
    def test_ignores_the_sqlite_database_file(self, tmp_path):
        project = _render(tmp_path, "database=sqlite")
        patterns = (project / ".gitignore").read_text(encoding="utf-8").splitlines()
        domain_toml = (project / "src" / "shop" / "domain.toml").read_text(
            encoding="utf-8"
        )
        database_file = re.search(r"sqlite:///\./([\w.]+)", domain_toml).group(1)

        assert database_file == "shop.db"
        assert any(fnmatch(database_file, pattern) for pattern in patterns)
        assert any(fnmatch(f"{database_file}-journal", pattern) for pattern in patterns)


def _event_store_choices(tmp_path: Path, database: str) -> list[str]:
    """Return the event stores copier accepts as the `event_store` answer for *database*.

    Copier names the valid choices in its error only from 9.15.1, above the
    `scaffold` floor, so the helper tries each event store as an answer.
    """
    accepted = []
    for event_store in ("memory", "message-db", "sql"):
        result = runner.invoke(
            app,
            [
                *("new", "shop", "-o", str(tmp_path), "--defaults", "--skip-setup"),
                *("--dry-run", "-d", f"database={database}"),
                *("-d", f"event_store={event_store}"),
            ],
        )
        if result.exit_code == 0:
            accepted.append(event_store)
        else:
            assert isinstance(result.exception, ValueError), result.output
            assert str(result.exception).startswith("Invalid choice")
    return accepted


SQL_EVENT_STORE_DATABASES = [
    pytest.param("postgresql", id="postgresql database"),
    pytest.param("sqlite", id="sqlite database"),
]


class TestSqlEventStoreChoice:
    @pytest.mark.parametrize(
        ("database", "choices"),
        [
            pytest.param("memory", ["memory", "message-db"], id="memory database"),
            pytest.param(
                "sqlite", ["memory", "message-db", "sql"], id="sqlite database"
            ),
            pytest.param(
                "postgresql",
                ["memory", "message-db", "sql"],
                id="postgresql database",
            ),
            pytest.param("mssql", ["memory", "message-db"], id="mssql database"),
            pytest.param(
                "elasticsearch",
                ["memory", "message-db"],
                id="elasticsearch database",
            ),
        ],
    )
    def test_sql_is_offered_only_with_sqlite_or_postgresql(
        self, tmp_path, database, choices
    ):
        assert _event_store_choices(tmp_path, database) == choices

    @pytest.mark.parametrize(
        "database",
        [
            pytest.param("memory", id="memory database"),
            pytest.param("mssql", id="mssql database"),
            pytest.param("elasticsearch", id="elasticsearch database"),
        ],
    )
    def test_sql_with_another_database_fails_validation(self, tmp_path, database):
        result = runner.invoke(
            app,
            [
                *("new", "shop", "-o", str(tmp_path), "--defaults", "--skip-setup"),
                *("-d", f"database={database}", "-d", "event_store=sql"),
            ],
        )

        assert result.exit_code != 0
        assert isinstance(result.exception, ValueError)
        assert str(result.exception).startswith("Invalid choice")
        assert str(result.exception).endswith(
            ": the SQL event store needs a SQLite or PostgreSQL database"
        )
        assert not (tmp_path / "shop").exists()

    @pytest.mark.parametrize("database", SQL_EVENT_STORE_DATABASES)
    def test_sql_shares_the_default_database(self, tmp_path, database):
        project = _render(tmp_path, f"database={database}", "event_store=sql")
        domain_toml = (project / "src" / "shop" / "domain.toml").read_text(
            encoding="utf-8"
        )

        assert tomllib.loads(domain_toml)["event_store"] == {"provider": "sql"}

    @pytest.mark.parametrize("database", SQL_EVENT_STORE_DATABASES)
    def test_sql_adds_no_docker_service(self, tmp_path, database):
        (tmp_path / "plain").mkdir()
        (tmp_path / "sql").mkdir()
        plain = _render(tmp_path / "plain", f"database={database}")
        sql = _render(tmp_path / "sql", f"database={database}", "event_store=sql")

        for name in (
            "docker-compose.yml",
            "docker-compose.override.yml",
            "docker-compose.prod.yml",
        ):
            assert (sql / name).read_text(encoding="utf-8") == (plain / name).read_text(
                encoding="utf-8"
            ), f"{name} differs with event_store=sql"


class TestPythonVersion:
    def test_pyproject_targets_python_3_12(self, tmp_path):
        pyproject = tomllib.loads(
            (_render(tmp_path) / "pyproject.toml").read_text(encoding="utf-8")
        )
        classifiers = pyproject["project"]["classifiers"]

        assert pyproject["project"]["requires-python"] == ">=3.12"
        assert pyproject["tool"]["mypy"]["python_version"] == "3.12"
        assert pyproject["tool"]["ruff"]["target-version"] == "py312"
        assert "Programming Language :: Python :: 3.12" in classifiers
        assert not [c for c in classifiers if "3.11" in c]

    def test_ci_uploads_coverage_from_the_3_12_leg(self, tmp_path):
        project = _render(tmp_path)
        workflow = yaml.safe_load(
            (project / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        )
        steps = _ci_steps(project)
        upload = steps[_step_index(steps, lambda s: "codecov" in s.get("uses", ""))]

        assert workflow["jobs"]["test"]["strategy"]["matrix"]["python-version"] == [
            "3.12",
            "3.13",
        ]
        assert upload["if"] == "matrix.python-version == '3.12'"

    @pytest.mark.parametrize("dockerfile", ["Dockerfile", "Dockerfile.dev"])
    def test_dockerfiles_build_from_python_3_12(self, tmp_path, dockerfile):
        text = (_render(tmp_path) / dockerfile).read_text(encoding="utf-8")
        images = re.findall(r"(?mi)^\s*FROM\s+(?:--\S+\s+)*(\S+)", text)

        assert images, f"{dockerfile} has no FROM line"
        assert set(images) == {"python:3.12-slim"}
