import pytest

from protean.utils.dependencies import missing_dependency_message

# The ADR on the runtime dependency boundary and feature extras (ADR-0029)
# defines the extras that `missing_dependency_message` names.

pytestmark = pytest.mark.no_test_domain


def test_message_names_the_package_extra_and_feature():
    msg = missing_dependency_message("copier", "scaffold", "'protean new'")

    assert "copier" in msg
    assert "'protean new'" in msg
    # The caller pastes this install command, with its bracketed extra, into a
    # terminal.
    assert 'pip install "protean[scaffold]"' in msg


def test_message_is_a_single_actionable_line_per_extra():
    for package, extra in [
        ("fastapi", "server"),
        ("IPython", "shell"),
        ("copier", "scaffold"),
        ("mcp", "mcp"),
    ]:
        msg = missing_dependency_message(package, extra, "a feature")
        assert msg.startswith("a feature requires the")
        assert f"protean[{extra}]" in msg
