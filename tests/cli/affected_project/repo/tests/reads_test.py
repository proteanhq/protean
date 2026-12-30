import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read_pages(count: int) -> None:
    pages = sorted((ROOT / "pages").iterdir())[:count]
    assert len(pages) == count
    for page in pages:
        page.read_text(encoding="utf-8")


def test_reads_fifty_pages() -> None:
    _read_pages(50)


def test_reads_forty_nine_pages() -> None:
    _read_pages(49)


def test_reads_a_page() -> None:
    assert (ROOT / "docs" / "page.md").read_text(encoding="utf-8")


def test_reads_a_config_by_relative_path() -> None:
    with open(os.path.join("tests", "shop.toml"), encoding="utf-8") as config:
        assert config.read()


def test_reads_a_helper_as_text() -> None:
    assert (ROOT / "tests" / "helpers.py").read_text(encoding="utf-8")


def test_reads_a_source_file_as_text() -> None:
    assert (ROOT / "src" / "protean" / "shop.py").read_text(encoding="utf-8")


def test_writes_a_page() -> None:
    with (ROOT / "docs" / "unread.md").open("a", encoding="utf-8"):
        pass
