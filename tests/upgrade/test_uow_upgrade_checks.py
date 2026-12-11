from __future__ import annotations

import ast
import importlib
import sys
from unittest.mock import MagicMock, patch

import pytest

from protean.upgrade import _check_unit_of_work_transaction
from protean.upgrade_uow import (
    _external_io_in,
    _http_names,
    _lexically_nested,
    _uow_withs,
    scan_domain_source,
)

# These checks come from the transaction change in ADR-0027. They read the
# domain's source, so most tests run the AST helpers on source snippets and
# build no domain per case. Almost every correct handler calls
# `repository_for(Order).get(id)` inside a Unit of Work. A check that flags that
# call fires on correct code, and users learn to ignore it. The false-positive
# tests matter at least as much as the positive ones.


def parse(src: str) -> ast.Module:
    return ast.parse(src)


def io_sites(src: str) -> list[str]:
    tree = parse(src)
    names = _http_names(tree)
    return [
        label
        for block in _uow_withs(tree)
        for label, _ in _external_io_in(block, names)
    ]


class TestFindingUnitOfWorkBlocks:
    def test_finds_plain_block(self):
        assert len(_uow_withs(parse("with UnitOfWork():\n    pass"))) == 1

    def test_finds_qualified_block(self):
        assert len(_uow_withs(parse("with protean.UnitOfWork():\n    pass"))) == 1

    def test_finds_async_block(self):
        src = "async def f():\n    async with UnitOfWork():\n        pass"
        assert len(_uow_withs(parse(src))) == 1

    def test_ignores_other_context_managers(self):
        assert _uow_withs(parse("with open('f'):\n    pass")) == []


class TestNestedDetection:
    def test_detects_direct_nesting(self):
        src = "with UnitOfWork():\n    with UnitOfWork():\n        pass"
        assert len(_lexically_nested(parse(src))) == 1

    def test_detects_nesting_behind_a_branch(self):
        src = (
            "with UnitOfWork():\n"
            "    if flag:\n"
            "        with UnitOfWork():\n"
            "            pass\n"
        )
        assert len(_lexically_nested(parse(src))) == 1

    def test_sequential_blocks_are_not_nested(self):
        src = "with UnitOfWork():\n    pass\nwith UnitOfWork():\n    pass"
        assert _lexically_nested(parse(src)) == []

    def test_reports_the_inner_line_not_the_outer(self):
        src = "with UnitOfWork():\n    x = 1\n    with UnitOfWork():\n        pass"
        assert _lexically_nested(parse(src)) == [3]


class TestExternalIoDetection:
    def test_module_level_http_call(self):
        src = "import httpx\nwith UnitOfWork():\n    httpx.post(url, json=payload)\n"
        assert io_sites(src) == ["httpx.post()"]

    def test_client_stored_on_self(self):
        """A webhook dispatcher builds its client once and posts from it later."""
        src = (
            "import httpx\n"
            "class D:\n"
            "    def __init__(self):\n"
            "        self._client = httpx.Client()\n"
            "    def run(self):\n"
            "        with UnitOfWork():\n"
            "            self._client.post(url)\n"
        )
        assert io_sites(src) == ["self._client.post()"]

    def test_aliased_import(self):
        src = "import requests as rq\nwith UnitOfWork():\n    rq.get(url)\n"
        assert io_sites(src) == ["rq.get()"]

    def test_from_import(self):
        src = (
            "from urllib.request import urlopen\nwith UnitOfWork():\n    urlopen(url)\n"
        )
        assert io_sites(src) == ["urlopen()"]

    def test_broker_publish(self):
        src = "with UnitOfWork():\n    broker.publish(stream, message)\n"
        assert io_sites(src) == ["publish()"]

    def test_email_send(self):
        src = "with UnitOfWork():\n    mailer.send_email(to, body)\n"
        assert io_sites(src) == ["send_email()"]

    def test_reports_every_call_not_just_the_first(self):
        src = "import httpx\nwith UnitOfWork():\n    httpx.post(a)\n    httpx.post(b)\n"
        assert len(io_sites(src)) == 2


class TestDoesNotFireOnCorrectCode:
    def test_repository_get_is_not_http(self):
        src = "with UnitOfWork():\n    order = repository_for(Order).get(order_id)\n"
        assert io_sites(src) == []

    def test_repository_add_and_get_on_a_variable(self):
        src = (
            "with UnitOfWork():\n"
            "    repo = repository_for(Order)\n"
            "    order = repo.get(order_id)\n"
            "    repo.add(order)\n"
        )
        assert io_sites(src) == []

    def test_http_verb_without_an_http_import(self):
        src = "with UnitOfWork():\n    self._store.get(key)\n"
        assert io_sites(src) == []

    def test_http_call_outside_the_block_is_ignored(self):
        src = (
            "import httpx\n"
            "with UnitOfWork():\n"
            "    repository_for(Order).add(order)\n"
            "httpx.post(url)\n"
        )
        assert io_sites(src) == []

    def test_dict_get_is_not_http(self):
        src = "import httpx\nwith UnitOfWork():\n    value = payload.get('key')\n"
        assert io_sites(src) == []

    def test_no_uow_means_nothing_to_report(self):
        src = "import httpx\nhttpx.post(url)\n"
        assert io_sites(src) == []

    @pytest.mark.parametrize(
        "helper", ["urlencode", "urljoin", "quote", "unquote", "urlparse"]
    )
    def test_url_helpers_are_not_io(self, helper):
        """These helpers come from a module on the HTTP list and make no request.

        A rule that flagged every imported name would flag them. Code inside a
        Unit of Work often calls them to build a request it sends after the block.
        """
        src = (
            f"from urllib.parse import {helper}\n"
            "with UnitOfWork():\n"
            f"    value = {helper}(payload)\n"
        )
        assert io_sites(src) == []

    def test_building_a_client_is_not_io(self):
        src = (
            "from requests import Session\n"
            "with UnitOfWork():\n"
            "    session = Session()\n"
        )
        assert io_sites(src) == []

    def test_a_verb_imported_from_an_http_library_is_still_io(self):
        # The rule skips the names in `test_url_helpers_are_not_io` and
        # `test_building_a_client_is_not_io`. The rule must still flag a verb
        # imported from an HTTP library.
        src = "from httpx import get\nwith UnitOfWork():\n    get(url)\n"
        assert io_sites(src) == ["get()"]


class TestNestedBlocksAreNotDoubleCounted:
    def test_inner_block_calls_belong_to_the_inner_block(self):
        src = (
            "import httpx\n"
            "with UnitOfWork():\n"
            "    with UnitOfWork():\n"
            "        httpx.post(url)\n"
        )
        # The scan finds both blocks and counts the call once, for the inner block.
        assert io_sites(src) == ["httpx.post()"]


class TestHttpNameTracking:
    def test_no_http_import_means_no_tracked_names(self):
        assert _http_names(parse("import json\nx = json.loads(s)\n")) == set()

    def test_import_seeds_the_name(self):
        assert "httpx" in _http_names(parse("import httpx\n"))

    def test_assignment_propagates(self):
        tree = parse("import requests\ns = requests.Session()\n")
        assert "s" in _http_names(tree)

    @pytest.mark.parametrize("module", ["httpx", "requests", "urllib3", "aiohttp"])
    def test_each_known_library(self, module):
        assert module in _http_names(parse(f"import {module}\n"))


class TestFindingsFromAScannedDomain:
    """Build the findings from a patched scan result.

    `TestScanAgainstRealSource` runs the scan itself. The check adds a review
    note to a domain with Unit of Work blocks and no lexical nesting, because a
    static scan cannot see indirect nesting.
    """

    def _findings(self, nested, io_sites, total):
        with patch(
            "protean.upgrade.scan_domain_source",
            return_value=(nested, io_sites, total),
        ):
            return {f.code: f for f in _check_unit_of_work_transaction(MagicMock())}

    def test_clean_domain_reports_nothing(self):
        assert self._findings([], [], 0) == {}

    def test_nesting_is_a_warning(self):
        found = self._findings(["m:3"], [], 2)
        assert found["NESTED_UNIT_OF_WORK"].level == "warning"
        assert "m:3" in found["NESTED_UNIT_OF_WORK"].detail
        # The review note goes only to a domain with no nesting found.
        assert "UNIT_OF_WORK_NESTING_REVIEW" not in found

    def test_blocks_without_nesting_get_the_review_note(self):
        found = self._findings([], [], 7)
        note = found["UNIT_OF_WORK_NESTING_REVIEW"]
        assert note.level == "info"
        assert "7 Unit of Work block(s)" in note.title

    def test_io_is_a_warning_and_is_independent_of_nesting(self):
        found = self._findings([], ["m:9 (httpx.post())"], 1)
        assert found["IO_INSIDE_UNIT_OF_WORK"].level == "warning"
        assert "httpx.post()" in found["IO_INSIDE_UNIT_OF_WORK"].detail

    def test_both_hazards_are_reported_together(self):
        found = self._findings(["m:3"], ["m:9 (publish())"], 4)
        assert {"NESTED_UNIT_OF_WORK", "IO_INSIDE_UNIT_OF_WORK"} <= set(found)

    def test_long_lists_are_truncated_with_a_count(self):
        found = self._findings([f"m:{i}" for i in range(25)], [], 25)
        assert "(and 15 more)" in found["NESTED_UNIT_OF_WORK"].detail


class TestHelperEdges:
    def test_a_non_call_context_manager_is_not_a_uow(self):
        assert _uow_withs(parse("with some_cm:\n    pass")) == []

    def test_a_subscript_call_is_not_a_uow(self):
        # The call's `func` is a subscript, which has no name to compare.
        assert _uow_withs(parse("with managers[0]():\n    pass")) == []

    def test_assignment_from_an_unnamed_source_is_skipped(self):
        # A subscripted call has no root name to trace to an HTTP import.
        tree = parse("import httpx\nc = make()[0]\n")
        assert "c" not in _http_names(tree)

    def test_a_bare_call_to_an_imported_client_is_io(self):
        src = (
            "from httpx import get\n"
            "with UnitOfWork():\n"
            "    get('https://example.test')\n"
        )
        assert io_sites(src) == ["get()"]


@pytest.mark.no_test_domain
class TestScanAgainstRealSource:
    """Run the scan on a domain package written to disk.

    The other test classes parse snippets or patch the scan, so only these tests
    run the walk over a domain's modules.
    """

    def _domain_at(self, tmp_path, body: str):
        pkg = tmp_path / "scanapp"
        pkg.mkdir()
        (pkg / "__init__.py").write_text("")
        (pkg / "domain.py").write_text(body)
        sys.path.insert(0, str(tmp_path))
        try:
            module = importlib.import_module("scanapp.domain")
            module.domain.init(traverse=False)
            return module.domain
        finally:
            sys.path.remove(str(tmp_path))

    def teardown_method(self):
        for name in [m for m in sys.modules if m.startswith("scanapp")]:
            del sys.modules[name]

    def test_scan_finds_both_hazards_in_real_source(self, tmp_path):
        domain = self._domain_at(
            tmp_path,
            "import httpx\n"
            "from protean import Domain, UnitOfWork\n"
            "from protean.fields import String\n"
            "\n"
            "domain = Domain(name='Scan')\n"
            "\n"
            "@domain.aggregate\n"
            "class Order:\n"
            "    status = String()\n"
            "\n"
            "def handle(order_id):\n"
            "    with UnitOfWork():\n"
            "        order = domain.repository_for(Order).get(order_id)\n"
            "        httpx.post('https://hook', json={'id': order_id})\n"
            "        with UnitOfWork():\n"
            "            domain.repository_for(Order).add(order)\n",
        )

        with domain.domain_context():
            nested, io_sites_found, total = scan_domain_source(domain)

        assert total == 2, "both the outer and inner blocks should be counted"
        assert len(nested) == 1
        assert len(io_sites_found) == 1
        assert "httpx.post()" in io_sites_found[0]
        # The repository `get()` call beside the HTTP call is not I/O.
        assert not any("get()" in s for s in io_sites_found)

    def test_scan_of_a_clean_domain_reports_nothing(self, tmp_path):
        domain = self._domain_at(
            tmp_path,
            "from protean import Domain, UnitOfWork\n"
            "from protean.fields import String\n"
            "\n"
            "domain = Domain(name='Scan')\n"
            "\n"
            "@domain.aggregate\n"
            "class Order:\n"
            "    status = String()\n"
            "\n"
            "def handle(order_id):\n"
            "    with UnitOfWork():\n"
            "        domain.repository_for(Order).get(order_id)\n",
        )

        with domain.domain_context():
            nested, io_sites_found, total = scan_domain_source(domain)

        assert (nested, io_sites_found) == ([], [])
        assert total == 1


@pytest.mark.no_test_domain
class TestScanScopeMatchesTheDocs:
    """Pin the scan scope that `docs/reference/cli/upgrade-check.md` describes.

    The scan reads explicit `with UnitOfWork()` blocks only. A `@handle` or
    `@use_case` method runs in a Unit of Work that the scan cannot see. The scan
    reports no block inside such a method as nested. These tests fail when the
    scan starts to cover those methods. Whoever changes the scan updates the
    "What the source checks cover" section of the page in the same commit.
    """

    SOURCE = (
        "import httpx\n"
        "from protean import Domain, UnitOfWork, handle, use_case\n"
        "from protean.fields import Identifier, String\n"
        "\n"
        "domain = Domain(name='Scope')\n"
        "\n"
        "@domain.aggregate\n"
        "class Order:\n"
        "    status = String()\n"
        "\n"
        "@domain.event(part_of=Order)\n"
        "class OrderPlaced:\n"
        "    order_id = Identifier()\n"
        "\n"
        "@domain.event_handler(part_of=Order)\n"
        "class Notify:\n"
        "    @handle(OrderPlaced)\n"
        "    def on_placed(self, event):\n"
        "        domain.repository_for(Order).get(event.order_id)\n"
        "        httpx.post('https://hook/handler', json={})\n"
        "\n"
        "@domain.application_service(part_of=Order)\n"
        "class Orders:\n"
        "    @use_case\n"
        "    def confirm(self, order_id):\n"
        "        domain.repository_for(Order).get(order_id)\n"
        "        httpx.post('https://hook/use-case', json={})\n"
    )

    EXPLICIT_BLOCKS = (
        "\n"
        "@domain.event_handler(part_of=Order)\n"
        "class NotifyInBlock:\n"
        "    @handle(OrderPlaced)\n"
        "    def on_placed(self, event):\n"
        "        with UnitOfWork():\n"
        "            httpx.post('https://hook/handler-block', json={})\n"
        "\n"
        "@domain.application_service(part_of=Order)\n"
        "class OrdersInBlock:\n"
        "    @use_case\n"
        "    def confirm(self, order_id):\n"
        "        with UnitOfWork():\n"
        "            httpx.post('https://hook/use-case-block', json={})\n"
    )

    def _domain_at(self, tmp_path, body: str):
        pkg = tmp_path / "scopeapp"
        pkg.mkdir()
        (pkg / "__init__.py").write_text("")
        (pkg / "domain.py").write_text(body)
        sys.path.insert(0, str(tmp_path))
        try:
            module = importlib.import_module("scopeapp.domain")
            module.domain.init(traverse=False)
            return module.domain
        finally:
            sys.path.remove(str(tmp_path))

    def teardown_method(self):
        for name in [m for m in sys.modules if m.startswith("scopeapp")]:
            del sys.modules[name]

    def test_io_in_handler_and_use_case_bodies_is_not_scanned(self, tmp_path):
        domain = self._domain_at(tmp_path, self.SOURCE)

        with domain.domain_context():
            nested, io_sites_found, total = scan_domain_source(domain)

        assert (nested, io_sites_found, total) == ([], [], 0)

    def test_explicit_blocks_in_those_methods_are_scanned_but_not_nested(
        self, tmp_path
    ):
        domain = self._domain_at(tmp_path, self.SOURCE + self.EXPLICIT_BLOCKS)

        with domain.domain_context():
            nested, io_sites_found, total = scan_domain_source(domain)

        assert total == 2
        assert len(io_sites_found) == 2
        assert all("httpx.post()" in site for site in io_sites_found)
        # The framework opens a Unit of Work around each method, and the scan
        # cannot see it, so it reports no nesting.
        assert nested == []
