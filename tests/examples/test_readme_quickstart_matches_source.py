"""GitHub does not render pymdownx snippet markers, so the README holds a copy of the quickstart region of blog.py."""

import os
import re
import subprocess
import sys

import pytest

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_README_PATH = os.path.join(_REPO_ROOT, "README.md")
_BLOG_PATH = os.path.join(_REPO_ROOT, "examples", "reference_app", "blog.py")

_QUICKSTART_HEADING = "## Quick Start"
_QUICKSTART_HEADING_RE = re.compile(r"^## Quick Start\s*$", re.MULTILINE)
_NEXT_HEADING_RE = re.compile(r"^#{1,2} ", re.MULTILINE)
_START_MARKER = "# --8<-- [start:quickstart]"
_END_MARKER = "# --8<-- [end:quickstart]"

# pymdownx copies named regions of blog.py into the docs quickstart. The
# module therefore nests markers such as ``# --8<-- [start:aggregate]`` inside
# the ``quickstart`` region. pymdownx drops marker lines when it extracts a
# region. The README copy has none, so the comparison drops them too.
_SNIPPET_SECTION_MARKER_RE = re.compile(r"^# --8<-- \[(?:start|end):[a-z][\w-]*\]$")


def _reader_env() -> dict[str, str]:
    """Return this process's environment without the variables that pick a Protean environment.

    The pytest plugin sets ``PROTEAN_ENV=test``, which raises the log level to
    WARNING and hides the access log lines. A reader's shell sets none of them.
    """
    return {
        key: value
        for key, value in os.environ.items()
        if key not in {"PROTEAN_ENV", "ENV", "ENVIRONMENT", "PROTEAN_LOG_LEVEL"}
    }


def _strip_snippet_section_markers(text: str) -> str:
    return "\n".join(
        line for line in text.split("\n") if not _SNIPPET_SECTION_MARKER_RE.match(line)
    )


def _extract_readme_quickstart_block(readme_text: str) -> str:
    heading_matches = list(_QUICKSTART_HEADING_RE.finditer(readme_text))
    assert len(heading_matches) == 1, (
        f"Expected exactly one {_QUICKSTART_HEADING!r} heading line in README.md, "
        f"found {len(heading_matches)}"
    )

    section_start = heading_matches[0].end()
    next_heading = _NEXT_HEADING_RE.search(readme_text, section_start)
    section_end = next_heading.start() if next_heading else len(readme_text)
    section = readme_text[section_start:section_end]

    fence_count = section.count("```python")
    assert fence_count == 1, (
        f"Expected exactly one fenced python block in the {_QUICKSTART_HEADING!r} "
        f"section, found {fence_count}"
    )

    _, remainder = section.split("```python", 1)
    block, closing_fence, _ = remainder.partition("```")
    assert closing_fence, "Quick Start python block is missing its closing fence"
    assert block.startswith("\n"), (
        "Expected a newline directly after the ```python fence"
    )
    assert block.endswith("\n"), "Expected a newline directly before the closing fence"
    return block[1:-1]


def _extract_blog_quickstart_region(blog_text: str) -> str:
    start_count = blog_text.count(_START_MARKER)
    end_count = blog_text.count(_END_MARKER)
    assert start_count == 1, (
        f"Expected exactly one {_START_MARKER!r} marker in blog.py, found {start_count}"
    )
    assert end_count == 1, (
        f"Expected exactly one {_END_MARKER!r} marker in blog.py, found {end_count}"
    )

    _, remainder = blog_text.split(_START_MARKER, 1)
    region, _, _ = remainder.partition(_END_MARKER)
    assert region.startswith("\n"), "Expected a newline directly after the start marker"
    assert region.endswith("\n"), "Expected a newline directly before the end marker"
    return _strip_snippet_section_markers(region[1:-1])


@pytest.mark.no_test_domain
class TestReadmeQuickstartMatchesSource:
    @pytest.fixture()
    def readme_block(self) -> str:
        with open(_README_PATH, encoding="utf-8") as f:
            return _extract_readme_quickstart_block(f.read())

    @pytest.fixture()
    def blog_region(self) -> str:
        with open(_BLOG_PATH, encoding="utf-8") as f:
            return _extract_blog_quickstart_region(f.read())

    def test_extracted_blocks_are_non_empty_with_anchor_lines(
        self, readme_block, blog_region
    ):
        """An extractor that returns "" for both sides would pass the verbatim comparison."""
        for block in (readme_block, blog_region):
            assert block, "Extracted block is empty"
            assert "from protean import (" in block
            assert "class PublishedPostsFeed" in block

    def test_quickstart_takes_current_domain_from_the_public_api(
        self, readme_block, blog_region
    ):
        for block in (readme_block, blog_region):
            assert "    current_domain,\n" in block
            assert "protean.utils.globals" not in block

    def test_quickstart_sets_no_log_level(self, readme_block, blog_region):
        for block in (readme_block, blog_region):
            assert '["level"]' not in block
            assert "PROTEAN_LOG_LEVEL" not in block

    def test_readme_block_matches_blog_source_verbatim(self, readme_block, blog_region):
        assert readme_block == blog_region, (
            "README.md 'Quick Start' block has drifted from the marked region "
            "in examples/reference_app/blog.py. Re-copy the region between "
            f"{_START_MARKER!r} and {_END_MARKER!r} into the README verbatim."
        )

    def test_readme_block_runs_and_prints_the_arc(self, readme_block, tmp_path):
        script = tmp_path / "readme_quickstart.py"
        script.write_text(readme_block, encoding="utf-8")

        result = subprocess.run(
            [sys.executable, str(script)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            env=_reader_env(),
        )

        assert result.returncode == 0, (
            f"README Quick Start block failed to run.\nstdout:\n{result.stdout}\n"
            f"stderr:\n{result.stderr}"
        )
        assert result.stderr == "", (
            "The run printed to stderr, which the page does not show"
        )
        assert "Event handled: post published (Hello, Protean!)" in result.stdout
        assert "Post created: Hello, Protean! (status: PUBLISHED)" in result.stdout
        assert "Published posts feed: 1 row(s)" in result.stdout
        assert "  - Hello, Protean!" in result.stdout


@pytest.mark.no_test_domain
class TestExtractorsAreVerbatim:
    def test_readme_extractor_keeps_edge_blank_lines(self):
        readme = "## Quick Start\n\n```python\n\nx = 1\n\n```\n"
        assert _extract_readme_quickstart_block(readme) == "\nx = 1\n"

    def test_blog_extractor_keeps_edge_blank_lines(self):
        blog = f"{_START_MARKER}\n\nx = 1\n\n{_END_MARKER}\n"
        assert _extract_blog_quickstart_region(blog) == "\nx = 1\n"

    def test_a_blank_line_only_difference_fails_the_comparison(self):
        readme = "## Quick Start\n\n```python\n\nx = 1\n```\n"
        blog = f"{_START_MARKER}\nx = 1\n{_END_MARKER}\n"
        assert _extract_readme_quickstart_block(
            readme
        ) != _extract_blog_quickstart_region(blog)

    def test_readme_extractor_rejects_an_unclosed_fence(self):
        with pytest.raises(AssertionError, match="closing fence"):
            _extract_readme_quickstart_block("## Quick Start\n\n```python\nx = 1\n")

    def test_readme_extractor_rejects_code_on_the_fence_line(self):
        with pytest.raises(AssertionError, match="newline directly after"):
            _extract_readme_quickstart_block("## Quick Start\n\n```pythonx = 1\n```\n")

    def test_blog_extractor_rejects_an_indented_end_marker(self):
        with pytest.raises(AssertionError, match="newline directly before"):
            _extract_blog_quickstart_region(
                f"{_START_MARKER}\nx = 1\n    {_END_MARKER}\n"
            )

    def test_blog_extractor_strips_nested_section_markers(self):
        blog = (
            f"{_START_MARKER}\n"
            "# --8<-- [start:aggregate]\n"
            "x = 1\n"
            "# --8<-- [end:aggregate]\n"
            f"{_END_MARKER}\n"
        )
        region = _extract_blog_quickstart_region(blog)
        assert "--8<--" not in region
        assert region == "x = 1"

    def test_readme_matches_a_source_that_carries_nested_markers(self):
        readme = "## Quick Start\n\n```python\nx = 1\ny = 2\n```\n"
        blog = (
            f"{_START_MARKER}\n"
            "# --8<-- [start:one]\n"
            "x = 1\n"
            "# --8<-- [end:one]\n"
            "# --8<-- [start:two]\n"
            "y = 2\n"
            "# --8<-- [end:two]\n"
            f"{_END_MARKER}\n"
        )
        assert _extract_readme_quickstart_block(
            readme
        ) == _extract_blog_quickstart_region(blog)

    def test_a_code_drift_inside_a_marked_region_still_fails(self):
        readme = "## Quick Start\n\n```python\nx = 1\ny = 2\n```\n"
        blog = (
            f"{_START_MARKER}\n"
            "# --8<-- [start:one]\n"
            "x = 1\n"
            "# --8<-- [end:one]\n"
            "# --8<-- [start:two]\n"
            "y = 999\n"
            "# --8<-- [end:two]\n"
            f"{_END_MARKER}\n"
        )
        assert _extract_readme_quickstart_block(
            readme
        ) != _extract_blog_quickstart_region(blog)
