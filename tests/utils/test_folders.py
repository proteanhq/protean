import os
import sys
from pathlib import Path

import pytest

from protean.utils import folders

pytestmark = [
    pytest.mark.no_test_domain,
    pytest.mark.skipif(
        sys.platform == "win32" or os.geteuid() == 0,
        reason="chmod does not lock a folder for root or on Windows",
    ),
]

FIXES = (
    "Correct the permissions",
    "move the folder out of the domain folder",
    "start its name with '.'",
)


@pytest.fixture
def shop(tmp_path):
    root = tmp_path / "shop"
    (root / "orders").mkdir(parents=True)
    return root


@pytest.fixture
def lock():
    """Create a folder with the given files, set its mode, and restore the mode after the test."""
    locked = []

    def _lock(path: Path, mode: int, *files: str) -> Path:
        path.mkdir(parents=True)
        for name in files:
            (path / name).touch()
        locked.append(path)
        path.chmod(mode)
        return path

    yield _lock
    for path in locked:
        path.chmod(0o755)


class TestDirectoriesIn:
    @pytest.mark.parametrize("files", [(), ("models.py",)], ids=["empty", "with-file"])
    @pytest.mark.parametrize("mode", [0o000, 0o444, 0o111], ids=oct)
    def test_an_unreadable_subfolder_raises_with_its_path_and_the_fixes(
        self, shop, lock, mode, files
    ):
        locked = lock(shop / "locked", mode, *files)

        with pytest.raises(PermissionError) as exc:
            folders.directories_in(shop)

        message = str(exc.value)
        assert str(locked) in message
        assert [fix for fix in FIXES if fix not in message] == []
        assert exc.value.filename == str(locked)
        assert exc.value.errno == exc.value.__cause__.errno

    @pytest.mark.parametrize("mode", [0o000, 0o444, 0o111], ids=oct)
    def test_a_nested_unreadable_subfolder_is_the_one_named(self, shop, lock, mode):
        locked = lock(shop / "orders" / "archive" / "locked", mode)

        with pytest.raises(PermissionError) as exc:
            folders.directories_in(shop)

        assert exc.value.filename == str(locked)
        # One wrap only: the cause is the error of the operating system.
        assert exc.value.__cause__.__cause__ is None

    @pytest.mark.parametrize("name", [".data", "__pycache__"])
    @pytest.mark.parametrize("mode", [0o000, 0o444, 0o111], ids=oct)
    def test_an_unreadable_skipped_folder_is_left_out(self, shop, lock, name, mode):
        lock(shop / name, mode)

        assert folders.directories_in(shop) == [str(shop), str(shop / "orders")]

    @pytest.mark.parametrize("name", ["domain.toml", "pyvenv.cfg"])
    @pytest.mark.parametrize("mode", [0o000, 0o444], ids=oct)
    def test_a_marker_in_a_folder_that_cannot_be_searched_does_not_skip_it(
        self, shop, lock, name, mode
    ):
        locked = lock(shop / "locked", mode, name)

        with pytest.raises(PermissionError) as exc:
            folders.directories_in(shop)

        assert exc.value.filename == str(locked)

    @pytest.mark.parametrize("name", ["domain.toml", "pyvenv.cfg"])
    def test_a_marker_in_a_folder_that_can_only_be_searched_skips_it(
        self, shop, lock, name
    ):
        lock(shop / "locked", 0o111, name)

        assert folders.directories_in(shop) == [str(shop), str(shop / "orders")]

    @pytest.mark.parametrize("mode", [0o000, 0o444, 0o111], ids=oct)
    def test_an_unreadable_root_raises_with_the_one_fix_that_applies(
        self, shop, lock, mode
    ):
        locked = lock(shop / "root", mode)

        with pytest.raises(PermissionError) as exc:
            folders.directories_in(locked)

        message = str(exc.value)
        assert exc.value.filename == str(locked)
        assert [fix for fix in FIXES if fix in message] == ["Correct the permissions"]

    @pytest.mark.parametrize("name", ["domain.toml", "pyvenv.cfg"])
    def test_a_marker_that_links_into_an_unreadable_folder_raises(
        self, shop, lock, tmp_path, name
    ):
        link = shop / "orders" / name
        link.symlink_to(tmp_path / "outside" / name)
        outside = lock(tmp_path / "outside", 0o000, name)

        with pytest.raises(PermissionError) as exc:
            folders.directories_in(shop)

        message = str(exc.value)
        assert exc.value.filename == str(link)
        assert [fix for fix in FIXES if fix not in message] == []

        outside.chmod(0o755)
        assert folders.directories_in(shop) == [str(shop)]

    def test_a_marker_that_links_to_a_missing_file_does_not_count(self, shop, tmp_path):
        (shop / "orders" / "domain.toml").symlink_to(tmp_path / "missing.toml")

        assert folders.directories_in(shop) == [str(shop), str(shop / "orders")]

    def test_a_folder_deleted_during_the_walk_is_no_permission_error(
        self, shop, monkeypatch
    ):
        def delete(path):
            path.rmdir()
            return False

        monkeypatch.setattr(folders, "holds_config", delete)

        with pytest.raises(FileNotFoundError):
            folders.directories_in(shop)

    def test_a_link_into_an_unreadable_folder_is_left_out(self, shop, lock, tmp_path):
        outside = tmp_path / "outside"
        (shop / "linked").symlink_to(outside / "data", target_is_directory=True)
        lock(outside, 0o000)

        assert folders.directories_in(shop) == [str(shop), str(shop / "orders")]


class TestCheckReachable:
    def test_a_link_into_an_unreadable_folder_names_that_folder(
        self, shop, lock, tmp_path
    ):
        outside = lock(tmp_path / "outside", 0o000)
        (shop / "linked").symlink_to(outside / "data", target_is_directory=True)

        with pytest.raises(PermissionError) as exc:
            folders.check_reachable(shop / "linked")

        assert exc.value.filename == str(outside.resolve())

    @pytest.mark.parametrize("mode", [0o000, 0o444], ids=oct)
    def test_a_missing_path_in_a_folder_that_cannot_be_searched_raises(
        self, shop, lock, mode
    ):
        locked = lock(shop / "locked", mode)

        with pytest.raises(PermissionError) as exc:
            folders.check_reachable(locked / "missing")

        assert exc.value.filename == str(locked.resolve())

    @pytest.mark.parametrize("mode", [0o000, 0o444], ids=oct)
    def test_a_locked_folder_followed_by_two_dots_is_named(self, shop, lock, mode):
        locked = lock(shop / "locked", mode)

        with pytest.raises(PermissionError) as exc:
            folders.check_reachable(locked / ".." / "orders")

        assert exc.value.filename == str(locked.resolve())
        assert "Correct the permissions" in str(exc.value)

    @pytest.mark.parametrize("absolute", [True, False])
    def test_a_link_whose_target_leaves_a_locked_folder_names_that_folder(
        self, shop, lock, absolute
    ):
        locked = lock(shop / "locked", 0o000)
        start = locked if absolute else Path("locked")
        (shop / "linked").symlink_to(start / ".." / "orders", target_is_directory=True)

        with pytest.raises(PermissionError) as exc:
            folders.check_reachable(shop / "linked")

        assert exc.value.filename == str(locked.resolve())

    def test_a_relative_path_names_the_locked_folder(self, shop, lock, monkeypatch):
        locked = lock(shop / "locked", 0o000)
        monkeypatch.chdir(shop)

        with pytest.raises(PermissionError) as exc:
            folders.check_reachable(Path("locked/../orders"))

        assert exc.value.filename == str(locked.resolve())

    def test_a_permission_error_with_no_unsearchable_folder_is_raised_as_is(
        self, shop, monkeypatch
    ):
        stat = os.stat
        denied = PermissionError(13, "Permission denied", str(shop))

        def deny(path, *args, **kwargs):
            if path == shop:
                raise denied
            return stat(path, *args, **kwargs)

        monkeypatch.setattr(os, "stat", deny)

        with pytest.raises(PermissionError) as exc:
            folders.check_reachable(shop)

        assert exc.value is denied

    def test_a_reachable_or_missing_path_raises_nothing(self, shop):
        folders.check_reachable(shop)
        folders.check_reachable(shop / "missing")
        folders.check_reachable(shop / "missing" / "deeper")


class TestFolderRules:
    @pytest.mark.parametrize("mode", [0o000, 0o444], ids=oct)
    def test_files_in_a_folder_that_cannot_be_searched_do_not_count(
        self, shop, lock, mode
    ):
        locked = lock(shop / "locked", mode, "pyvenv.cfg", "domain.toml")

        assert folders.is_skipped(locked) is False
        assert folders.holds_config(locked) is False

        locked.chmod(0o755)
        assert folders.is_skipped(locked) is True
        assert folders.holds_config(locked) is True

    @pytest.mark.parametrize("mode", [0o000, 0o444], ids=oct)
    def test_a_path_below_a_folder_that_cannot_be_searched_is_no_link(
        self, shop, lock, mode
    ):
        locked = lock(shop / "locked", mode)

        assert folders.is_skipped(locked / "models") is False

    def test_a_linked_folder_is_skipped(self, shop):
        (shop / "linked").symlink_to(shop / "orders", target_is_directory=True)

        assert folders.is_skipped(shop / "linked") is True
        assert folders.is_skipped(shop / "orders") is False
