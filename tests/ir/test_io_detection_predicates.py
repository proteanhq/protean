"""Two checks call these predicates, so a wrong answer breaks both.

The ``IO_INSIDE_UNIT_OF_WORK`` upgrade check and the
``HANDLER_PERSISTS_AND_CALLS_OUT`` diagnostic call them. ``is_external_io_call``
answers whether a resolved callee reaches outside the process.
``is_persistence_call`` answers whether it reaches a repository. When the verb
check or the result for a degenerate input is wrong, both checks flag pure string
work or miss the common call shape.
"""

import pytest

from protean.ir.constants import is_external_io_call, is_persistence_call


class TestIsExternalIoCall:
    @pytest.mark.parametrize(
        "callee",
        [
            "httpx.post",
            "requests.get",
            "aiohttp.request",
            # urlopen and publish are unambiguous I/O names under any root.
            "urllib.request.urlopen",
            "some.broker.publish",
            "mailer.send_email",
        ],
    )
    def test_a_real_io_call_counts(self, callee):
        assert is_external_io_call(callee) is True

    @pytest.mark.parametrize(
        "callee",
        [
            # Rooted in an I/O module, but it only builds a string.
            "urllib.parse.urlencode",
            # The constructors make no request.
            "requests.Session",
            "httpx.Client",
            # An I/O verb outside any I/O module.
            "mymodule.get",
            # Neither an I/O verb nor an I/O module.
            "some.local.helper",
        ],
    )
    def test_a_non_io_call_does_not(self, callee):
        assert is_external_io_call(callee) is False

    @pytest.mark.parametrize("callee", [None, "", "bareword"])
    def test_a_degenerate_callee_is_false_not_an_error(self, callee):
        assert is_external_io_call(callee) is False


class TestIsPersistenceCall:
    @pytest.mark.parametrize(
        "callee",
        [
            "protean.current_domain.repository_for",
            # The common import spelling resolves to a different root, so the
            # match uses the trailing accessor name.
            "protean.utils.globals.current_domain.repository_for",
            "domain.repository_for",
        ],
    )
    def test_a_repository_access_counts(self, callee):
        assert is_persistence_call(callee) is True

    @pytest.mark.parametrize(
        "callee", [None, "", "repository_for_now", "some.other_for", "repo.get"]
    )
    def test_anything_else_does_not(self, callee):
        assert is_persistence_call(callee) is False
