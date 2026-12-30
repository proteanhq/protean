"""Import the example's ``delegating_broker`` package by name from ``sys.path``.

The broker registry stores an adapter by its dotted import path.
"""

import importlib
import os
import re
import subprocess
import sys
import tomllib
import typing
from collections.abc import Iterator

import pytest

from tests.docs.support import (
    DOCS,
    DOCS_SRC,
    REPO_ROOT,
    domain_from_config,
    outcome_counts,
)

_EXAMPLE = DOCS_SRC / "guides" / "write-an-adapter" / "broker"
if str(_EXAMPLE) not in sys.path:
    sys.path.insert(0, str(_EXAMPLE))

import delegating_broker

from protean.adapters.broker.inline import InlineBroker
from protean.domain import Domain
from protean.infra.broker import Broker
from protean.infra.registry import brokers
from protean.port.broker import (
    CAPABILITY_PORTS,
    BrokerCapabilities,
    DeadLetterQueuePort,
)
from tests.support.snippets import extract_toml_blocks

pytestmark = pytest.mark.no_test_domain

# Importing the example registers it, and every xdist worker imports this
# module at collection. Other tests read the registry's list of names, so the
# name is removed here and registered only while this module's tests run.
brokers._paths.pop("delegating_inline", None)

# The suite runs in a few seconds. The limit stops a run that hangs.
_CONFORMANCE_TIMEOUT = 300

_PAGE = DOCS / "guides" / "write-an-adapter" / "broker.md"

# The retired page, built from parts so that this file does not match its own
# search.
_RETIRED_PAGE = "custom" + "-brokers"

# Every guide under docs/guides/write-an-adapter/ has these sections, in this
# order.
_SECTIONS = [
    "What does the adapter implement?",
    "Declare capabilities",
    "Write the adapter",
    "Register it with an entry point",
    "Run the conformance suite",
    "Configure it in `domain.toml`",
]

# For each flag with a conformance module of its own, a node id prefix that
# matches only tests needing the flag, from the markers in
# tests/conformance/broker/. The other flags gate tests spread over many
# modules.
_FLAG_TESTS = {
    BrokerCapabilities.MESSAGE_ORDERING: "test_message_ordering.py::",
    BrokerCapabilities.BLOCKING_READ: "test_blocking_read.py::",
    BrokerCapabilities.DEAD_LETTER_QUEUE: "test_dead_letter_queue.py::",
    BrokerCapabilities.STREAM_PARTITIONING: "test_stream_partitioning.py::",
    BrokerCapabilities.STREAM_RETENTION: "test_stream_retention.py::",
}


def _run_conformance_suite() -> subprocess.CompletedProcess[str]:
    """Run the broker suite against the example, as a contributor would."""
    pythonpath = [str(_EXAMPLE)]
    if os.environ.get("PYTHONPATH"):
        pythonpath.append(os.environ["PYTHONPATH"])
    # The outer run's pytest and xdist settings must not reach the child run.
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("PYTEST_") and name != "PROTEAN_ENV"
    }
    env["PYTHONPATH"] = os.pathsep.join(pythonpath)
    try:
        return _run_pytest(env)
    except subprocess.TimeoutExpired as exc:
        # pytest shows the exception message and not its attributes, so the
        # output the child wrote so far goes into the message.
        output = _text(exc.stdout) + _text(exc.stderr)
        raise TimeoutError(
            f"The conformance run took longer than {_CONFORMANCE_TIMEOUT}s. "
            f"Output so far:\n{output}"
        ) from exc


def _text(stream: str | bytes | None) -> str:
    if isinstance(stream, bytes):
        return stream.decode(errors="replace")
    return stream or ""


def _run_pytest(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/conformance/broker",
            "-p",
            "delegating_broker",
            "--port",
            "broker",
            "--adapter",
            "delegating_inline",
            "-p",
            "no:cacheprovider",
            "-p",
            "no:randomly",
            "-q",
            "-rA",
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=_CONFORMANCE_TIMEOUT,
    )


@pytest.fixture(autouse=True, scope="module")
def registered_example() -> Iterator[None]:
    delegating_broker.register()
    yield
    brokers._paths.pop("delegating_inline", None)


@pytest.fixture(scope="module")
def conformance_run() -> subprocess.CompletedProcess[str]:
    return _run_conformance_suite()


@pytest.fixture
def domain(tmp_path) -> Iterator[Domain]:
    domain = domain_from_config("guides/write-an-adapter/broker/domain.toml", tmp_path)
    domain.init(traverse=False)
    with domain.domain_context():
        yield domain


def test_conformance_suite_passes_against_the_example(conformance_run):
    output = conformance_run.stdout + conformance_run.stderr

    assert conformance_run.returncode == 0, output
    counts = outcome_counts(conformance_run)
    assert counts.get("passed", 0) > 0, output
    assert "failed" not in counts and "errors" not in counts, output


def test_every_sub_protocol_flag_has_conformance_tests():
    assert set(CAPABILITY_PORTS) <= set(_FLAG_TESTS)


def test_conformance_run_executes_the_tests_the_declared_flags_gate(
    conformance_run, domain
):
    declared = domain.brokers["default"]._adapter.capabilities

    for flag, prefix in _FLAG_TESTS.items():
        skip_line = f"delegating_inline does not declare {flag.name}"
        passed_line = f"PASSED tests/conformance/broker/{prefix}"
        if flag in declared:
            assert skip_line not in conformance_run.stdout, flag.name
            assert passed_line in conformance_run.stdout, flag.name
        else:
            # The suite reports a flag the example does not declare as a skip.
            # Seeing that line shows the check above reads the real skip text.
            assert skip_line in conformance_run.stdout, flag.name
            assert passed_line not in conformance_run.stdout, flag.name


def test_example_declares_the_inline_broker_flags(domain):
    adapter = domain.brokers["default"]._adapter

    assert adapter.capabilities == (
        BrokerCapabilities.RELIABLE_MESSAGING | BrokerCapabilities.DEAD_LETTER_QUEUE
    )


def test_example_subclasses_the_port_of_each_declared_flag(domain):
    adapter = domain.brokers["default"]._adapter
    declared = [flag for flag in CAPABILITY_PORTS if flag in adapter.capabilities]
    assert declared

    for flag in declared:
        assert CAPABILITY_PORTS[flag] in type(adapter).__mro__, flag.name
    assert delegating_broker.DelegatingBroker.__bases__ == (DeadLetterQueuePort,)


def test_domain_toml_builds_the_example_adapter(domain):
    broker = domain.brokers["default"]

    assert isinstance(broker, Broker)
    assert isinstance(broker._adapter, delegating_broker.DelegatingBroker)
    assert isinstance(broker._adapter._delegate, InlineBroker)


def test_adapter_stores_its_name_domain_and_config(domain):
    adapter = domain.brokers["default"]._adapter

    assert adapter.name == "default"
    assert adapter.domain is domain
    assert adapter.config["provider"] == "delegating_inline"


def test_entry_point_names_the_register_function():
    path = _EXAMPLE / "entry-points.toml"
    data = tomllib.loads(path.read_text(encoding="utf-8"))

    target = data["project"]["entry-points"]["protean.brokers"]["delegating_inline"]
    assert target == "delegating_broker:register"

    module_name, attribute = target.split(":")
    resolved = getattr(importlib.import_module(module_name), attribute)
    assert resolved is delegating_broker.register


def test_example_implements_every_port_member():
    cls = delegating_broker.DelegatingBroker

    assert cls.__abstractmethods__ == frozenset()


def _protocol_members(protocol: type) -> set[str]:
    members: set[str] = set()
    for cls in protocol.__mro__:
        if getattr(cls, "_is_protocol", False) and cls is not typing.Protocol:
            members |= {name for name in vars(cls) if not name.startswith("_")}
            members |= set(getattr(cls, "__annotations__", {}))
    return members


def test_example_forwards_every_member_including_the_defaults():
    # The constructor sets these three, so the class does not define them.
    members = _protocol_members(DeadLetterQueuePort) - {"name", "domain", "config"}
    assert {"close", "mark_subscription_owned", "dlq_depth"} <= members

    missing = sorted(members - set(vars(delegating_broker.DelegatingBroker)))
    assert missing == []


def test_example_sets_no_private_attribute_but_its_delegate(domain):
    adapter = domain.brokers["default"]._adapter

    assert set(vars(adapter)) == {"name", "domain", "config", "_delegate"}


def test_example_builds_a_new_broker_when_its_configuration_changes(domain):
    before = domain.brokers["default"]

    domain.config["brokers"]["default"]["max_retries"] = 7
    domain.init(traverse=False)

    after = domain.brokers["default"]
    assert after is not before
    assert after._adapter.health().details["configuration"]["max_retries"] == 7


def test_published_message_reaches_the_delegate(domain):
    broker = domain.brokers["default"]
    broker.publish("invoices", {"invoice_id": "I1"})

    # Read straight from the delegate: the message went through it.
    messages = broker._adapter._delegate.read("invoices", "billing", 1)
    assert [message for _, message in messages] == [{"invoice_id": "I1"}]


def test_message_read_through_the_domain_is_acknowledged_once(domain):
    broker = domain.brokers["default"]
    broker.publish("orders", {"order_id": "1"})

    identifier, message = broker.get_next("orders", "order-processor")

    assert message == {"order_id": "1"}
    assert broker.ack("orders", identifier, "order-processor") is True
    assert broker.ack("orders", identifier, "order-processor") is False


def test_page_has_the_guide_sections_in_order():
    text = _PAGE.read_text(encoding="utf-8")

    headings = re.findall(r"^## (.+)$", text, flags=re.MULTILINE)
    assert headings == _SECTIONS


def test_page_links_to_the_flag_to_sub_protocol_table():
    text = _PAGE.read_text(encoding="utf-8")

    assert "../../reference/adapters/broker/index.md#capability-ports" in text


def test_each_toml_block_on_the_page_includes_one_example_file():
    blocks = extract_toml_blocks(_PAGE.read_text(encoding="utf-8"))
    assert blocks

    includes = sorted(block.source.strip() for block in blocks)
    assert includes == [
        '--8<-- "guides/write-an-adapter/broker/domain.toml"',
        '--8<-- "guides/write-an-adapter/broker/entry-points.toml"',
    ]


def test_conformance_section_shows_the_cli_command_and_the_source_checkout():
    text = _PAGE.read_text(encoding="utf-8")
    section = text.split("## Run the conformance suite\n", 1)[1].split("\n## ", 1)[0]

    assert "protean test test-adapter --port broker --provider <name>" in section
    assert "source checkout" in section


@pytest.mark.parametrize(
    ("listing", "link"),
    [
        ("mkdocs.yml", "guides/write-an-adapter/broker.md"),
        ("docs/overview/contents.md", "(../guides/write-an-adapter/broker.md)"),
        ("docs/guides/index.md", "(./write-an-adapter/broker.md)"),
        ("docs/guides/write-an-adapter/index.md", "(broker.md)"),
        ("docs/guides/how-do-i.md", "(./write-an-adapter/broker.md)"),
    ],
)
def test_listing_links_to_the_guide(listing, link):
    assert link in (REPO_ROOT / listing).read_text(encoding="utf-8")


def test_no_page_or_test_links_to_the_retired_page():
    folders = [DOCS, DOCS_SRC, REPO_ROOT / "tests"]
    paths = [REPO_ROOT / "mkdocs.yml"] + [
        path
        for folder in folders
        for path in folder.rglob("*")
        if path.suffix in {".md", ".py", ".toml", ".yml"} and path.is_file()
    ]
    assert len(paths) > 1

    found = [
        str(path.relative_to(REPO_ROOT))
        for path in paths
        if _RETIRED_PAGE in path.read_text(encoding="utf-8")
    ]
    assert found == []


def test_conformance_suite_reads_no_adapter_configuration_attribute():
    attribute = re.compile(
        r"_adapter\._(max_retries|retry_delay|message_timeout|enable_dlq)"
    )
    modules = sorted((REPO_ROOT / "tests" / "conformance").rglob("*.py"))
    assert modules

    found = [
        str(module.relative_to(REPO_ROOT))
        for module in modules
        if attribute.search(module.read_text(encoding="utf-8"))
    ]
    assert found == []
