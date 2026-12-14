import warnings
from pathlib import Path
from unittest.mock import patch

import pytest

from protean._deprecation import RemovedInProtean021Warning
from protean.testing import get_generic_test_dir

REPO_ROOT = Path(__file__).resolve().parents[2]


def generic_test_dir() -> Path:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RemovedInProtean021Warning)
        return get_generic_test_dir()


class TestGetGenericTestDir:
    def test_returns_path_when_directory_exists(self):
        result = generic_test_dir()
        assert isinstance(result, Path)
        assert result.is_dir()
        assert result.name == "database"

    def test_returns_the_database_suite_folder(self):
        assert generic_test_dir() == REPO_ROOT / "tests/conformance/database"

    def test_returned_path_contains_test_files(self):
        result = generic_test_dir()
        test_files = list(result.glob("test_*.py"))
        assert len(test_files) > 0

    def test_returned_path_contains_conftest(self):
        result = generic_test_dir()
        assert (result / "conftest.py").is_file()

    def test_raises_when_directory_not_found(self):
        with patch.object(Path, "is_dir", return_value=False):
            with pytest.raises(
                FileNotFoundError, match="conformance suite was not found"
            ):
                generic_test_dir()


class TestDeprecation:
    def test_each_call_warns_once_naming_the_removal_version(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            get_generic_test_dir()

        assert len(caught) == 1
        assert caught[0].category is RemovedInProtean021Warning
        message = str(caught[0].message)
        assert message.startswith(
            "protean.testing.get_generic_test_dir() is deprecated."
        )
        assert "protean test test-adapter --provider <name>" in message
        assert message.endswith("Will be removed in v0.21.0.")

    def test_the_warning_points_at_the_caller(self):
        with pytest.warns(RemovedInProtean021Warning) as caught:
            get_generic_test_dir()

        assert caught[0].filename == __file__
