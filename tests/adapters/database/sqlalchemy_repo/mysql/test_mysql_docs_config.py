"""Run the `domain.toml` snippets in the MySQL provider doc against a live server.

The tests read the published page with its `docs_src` includes expanded and run
each configuration block through `Domain.init()`. An option renamed in the code
and left unchanged in the doc fails here. A key can be spelled right and still be
read by no adapter. A text search over the page cannot find such a key.
"""

import re
from pathlib import Path

import pytest

from protean.adapters.database.sqlalchemy import MysqlDatabase
from protean.domain import Domain
from tests.shared import MARIADB_URI, MYSQL_URI, provider_adapter
from tests.support.snippets import expand_includes, extract_toml_blocks

pytestmark = [pytest.mark.mysql, pytest.mark.no_test_domain]

REPO_ROOT = Path(__file__).parents[5]
DOCS_SRC = REPO_ROOT / "docs_src"
DOC = REPO_ROOT / "docs" / "reference" / "adapters" / "database" / "mysql.md"

# The doc's URIs name an example host that does not exist in CI. The tests point
# only the address at the test server and use the provider name, the option names
# and the TOML of each snippet as published.
LIVE_URI = {
    "mysql+pymysql://": MYSQL_URI,
    "mariadb+pymysql://": MARIADB_URI,
}


def toml_snippets():
    """Return every ```toml fence in the doc that configures a whole database.

    The page includes each complete config from a file under `docs_src`. The
    function expands those includes first, as the docs build does. A fence marked
    `# fragment`, such as the TLS `connect_args` line, goes inside a database
    block and is left out.
    """
    text = expand_includes(DOC.read_text(encoding="utf-8"), [DOCS_SRC])
    return [block.source for block in extract_toml_blocks(text) if not block.fragment]


def repoint(snippet):
    """Swap the example address for the live test server's.

    After a key rename in the doc, a silent no-op would leave the snippet
    unchanged. The test would then fail for an unrelated reason or pass by luck.
    """
    for scheme, uri in LIVE_URI.items():
        if scheme not in snippet:
            continue
        live, count = re.subn(
            r'database_uri = ".*"', f'database_uri = "{uri}"', snippet
        )
        assert count == 1, (
            f"Expected exactly one `database_uri` line to repoint, found "
            f"{count}. The doc's config key may have drifted:\n{snippet}"
        )
        return live, scheme
    raise AssertionError(f"No known URI scheme in snippet:\n{snippet}")


def test_the_doc_still_carries_both_snippets():
    """A page rewrite that drops a snippet would make the tests below pass empty."""
    schemes = {repoint(s)[1] for s in toml_snippets()}

    assert schemes == set(LIVE_URI)


@pytest.mark.parametrize("snippet", toml_snippets(), ids=["mysql", "mariadb"])
def test_a_documented_config_initializes_a_live_domain(snippet, tmp_path):
    live, scheme = repoint(snippet)
    (tmp_path / "domain.toml").write_text(live, encoding="utf-8")

    domain = Domain(name="DocSnippet", root_path=str(tmp_path / "domain.py"))
    domain.init(traverse=False)

    provider = provider_adapter(domain, "default")
    try:
        assert isinstance(provider, MysqlDatabase)
        assert provider.ping()
        # `mariadb+pymysql://` and `mysql+pymysql://` are one provider under two
        # dialect names, and the doc says which scheme selects which.
        assert provider._engine.dialect.name == (
            "mariadb" if scheme.startswith("mariadb") else "mysql"
        )
    finally:
        provider.close()
