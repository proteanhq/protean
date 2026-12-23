import re
from uuid import uuid4

import pytest

from protean import Domain
from protean.adapters.event_store.memory import MemoryEventStore
from protean.adapters.event_store.message_db import MessageDBStore
from protean.exceptions import ConfigurationError
from protean.port.event_store import EventStoreCapabilities
from tests.docs.support import DOCS, DOCS_SRC, domain_from_config
from tests.shared import MESSAGE_DB_URI

MESSAGE_DB_CONFIG = DOCS_SRC / "adapters/eventstore/index/message_db.toml"
PAGE = DOCS / "reference/adapters/eventstore/index.md"

pytestmark = pytest.mark.no_test_domain


@pytest.mark.message_db
def test_message_db_configuration_connects(tmp_path, monkeypatch):
    (tmp_path / "domain.toml").write_text(MESSAGE_DB_CONFIG.read_text())
    monkeypatch.setenv("MESSAGE_DB_URL", MESSAGE_DB_URI)
    domain = Domain(root_path=str(tmp_path), name="Banking")
    domain.init(traverse=False)

    stream = f"doc_check-{uuid4()}"
    with domain.domain_context():
        store = domain.event_store._adapter
        store.write_message(stream, "Checked", {"n": 1})

        assert isinstance(store, MessageDBStore)
        assert [m["data"] for m in store.get_stream_messages(stream)] == [{"n": 1}]


def _first_column_of_table_headed(header: str) -> set[str]:
    lines = PAGE.read_text().splitlines()
    # The rows start after the header and the separator row.
    start = lines.index(header) + 2
    names = set()
    for line in lines[start:]:
        if not line.startswith("|"):
            break
        names.add(re.match(r"\| `(\w+)` \|", line).group(1))
    return names


def test_flag_table_lists_every_capability_flag():
    names = _first_column_of_table_headed("| Flag | What the store promises |")

    assert names == {member.name for member in EventStoreCapabilities}


def test_set_table_lists_every_named_set():
    names = _first_column_of_table_headed("| Set | Flags |")

    assert names
    single = {member.name for member in EventStoreCapabilities}
    named_sets = {
        name for name in EventStoreCapabilities.__members__ if name not in single
    }
    assert names == named_sets


def test_memory_configuration_shown_builds_a_memory_event_store(tmp_path):
    domain = domain_from_config("adapters/eventstore/index/memory.toml", tmp_path)
    domain.init(traverse=False)

    with domain.domain_context():
        assert type(domain.event_store._adapter) is MemoryEventStore


def test_changed_memory_provider_is_read(tmp_path):
    # The memory event store is also the default, so an unknown name shows the
    # key is read.
    text = (DOCS_SRC / "adapters/eventstore/index/memory.toml").read_text()
    assert 'provider = "memory"' in text
    text = text.replace('provider = "memory"', 'provider = "nosuch"')
    domain = domain_from_config(
        "adapters/eventstore/index/memory.toml", tmp_path, text=text
    )

    with pytest.raises(ConfigurationError, match="Unknown event store 'nosuch'"):
        domain.init(traverse=False)
        with domain.domain_context():
            domain.event_store._adapter
