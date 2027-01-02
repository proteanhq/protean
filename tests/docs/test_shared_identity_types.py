"""Each field that holds an aggregate's identity names that aggregate in the IR.

The examples under test are the quickstart, the tutorials and the patterns. They run
in a child interpreter, because other test modules import the ``bookshelf`` and
``identity`` packages, and closing their domains here would break those tests. This
module is also the script the child runs.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from protean import Aggregate, Command, Domain, Event
from protean.fields import auto, field
from protean.utils.inflection import underscore
from tests.docs.runners.docs_src_examples import (
    bound_domains,
    clean_up,
    example_modules,
    initialize,
    run_example,
)
from tests.docs.support import (
    DOCS,
    DOCS_SRC,
    EXAMPLE_TESTS_TIMEOUT,
    REPO_ROOT,
    module_name_for,
    package_dirs,
)
from tests.docs.test_docs_src_runs import MARKERS, discover_examples

pytestmark = pytest.mark.no_test_domain

EXAMPLES_ROOT = REPO_ROOT / "examples"
QUICKSTART = "reference_app/blog.py"
SCOPE = (
    "guides/getting-started/",
    "guides/domain-behavior/message-enrichment/003/",
    "patterns/",
)
PAGE_SCOPE = ("tutorials/", "patterns/")
TUTORIAL = "guides/getting-started/tutorial/"
CHILD_TIMEOUT = 240

EXAMPLES = [path for path in discover_examples(DOCS_SRC) if path.startswith(SCOPE)]

# Example -> {"Element.field": aggregate} for each field that holds an aggregate's
# identity under a name other than ``<aggregate>_id``.
OTHER_NAMES: dict[str, dict[str, str]] = {
    "guides/getting-started/es-tutorial/ch09/domain.py": {
        "Transfer.destination_account_id": "Account",
        "Transfer.source_account_id": "Account",
        "InitiateTransfer.destination_account_id": "Account",
        "InitiateTransfer.source_account_id": "Account",
        "TransferInitiated.destination_account_id": "Account",
        "TransferInitiated.source_account_id": "Account",
        "FundsTransferPM.destination_account_id": "Account",
        "FundsTransferPM.source_account_id": "Account",
    },
    "guides/getting-started/es-tutorial/ch18/domain.py": {
        "Transfer.destination_account_id": "Account",
        "Transfer.source_account_id": "Account",
        "InitiateTransfer.destination_account_id": "Account",
        "InitiateTransfer.source_account_id": "Account",
        "TransferInitiated.destination_account_id": "Account",
        "TransferInitiated.source_account_id": "Account",
        "FundsTransferPM.destination_account_id": "Account",
        "FundsTransferPM.source_account_id": "Account",
    },
    "guides/getting-started/tutorial/ch13/domain.py": {
        "Inventory.reserved_order_ids": "Order"
    },
    "guides/getting-started/tutorial/ch16/domain.py": {
        "Inventory.released_order_ids": "Order",
        "Inventory.reserved_order_ids": "Order",
    },
    "patterns/calling-external-systems-from-handlers/001/domain.py": {
        "ProfileSnapshot.snapshot_id": "ProfileSnapshot",
        "ProfileSnapshotStored.snapshot_id": "ProfileSnapshot",
        "Subscriber.applied_snapshot_ids": "ProfileSnapshot",
        "ApplyProfileSnapshot.snapshot_id": "ProfileSnapshot",
    },
    "patterns/command-idempotency/005/domain.py": {
        "BankAccount.account_id": "BankAccount",
        "DepositMoney.account_id": "BankAccount",
        "AccountOpened.account_id": "BankAccount",
        "MoneyDeposited.account_id": "BankAccount",
    },
    "patterns/command-idempotency/006/domain.py": {
        "TransferMoney.from_account": "Account",
        "TransferMoney.to_account": "Account",
        "MoneyDebited.from_account": "Account",
        "MoneyDebited.to_account": "Account",
    },
    "patterns/design-small-aggregates/006/domain.py": {
        "CustomerLoyalty.applied_order_ids": "Order"
    },
    "patterns/design-small-aggregates/007/domain.py": {
        "Inventory.applied_order_ids": "Order"
    },
    "patterns/factory-methods-for-aggregate-creation/001/domain.py": {
        "CreateReplacementOrder.original_order_id": "Order",
        "RenewSubscriptionOrder.previous_order_id": "Order",
    },
    "patterns/idempotent-event-handlers/001/domain.py": {
        "MoneyDebited.target_account_id": "Account",
        "Inventory.reserved_for_orders": "Order",
    },
    "patterns/idempotent-event-handlers/002/domain.py": {
        "PointTransaction.source_id": "Order"
    },
    "patterns/model-reference-data/003/domain.py": {
        "Currency.code": "Currency",
        "CurrencyDeactivated.code": "Currency",
    },
    "patterns/model-reference-data/004/domain.py": {
        "Currency.code": "Currency",
        "CurrencyAdded.code": "Currency",
        "CurrencyDeactivated.code": "Currency",
        "CurrencyOption.code": "Currency",
    },
    "patterns/one-aggregate-per-transaction/001/domain.py": {
        "Inventory.applied_order_ids": "Order"
    },
    "patterns/one-aggregate-per-transaction/002/domain.py": {
        "TransferMoney.from_account_id": "Account",
        "TransferMoney.to_account_id": "Account",
        "MoneyDebited.target_account_id": "Account",
    },
    "patterns/one-aggregate-per-transaction/003/domain.py": {
        "CustomerLoyalty.applied_order_ids": "Order",
        "Inventory.applied_order_ids": "Order",
    },
    "patterns/one-aggregate-per-transaction/004/domain.py": {
        "TransferMoney.from_account_id": "Account",
        "TransferMoney.to_account_id": "Account",
        "MoneyDebited.target_account_id": "Account",
        "CreditPolicy.policy_id": "CreditPolicy",
    },
    "patterns/optimistic-concurrency-as-design-tool/002/domain.py": {
        "SeatReservation.reservation_id": "SeatReservation",
        "ReserveSeat.reservation_id": "SeatReservation",
        "SeatReserved.reservation_id": "SeatReservation",
    },
    "patterns/optimistic-concurrency-as-design-tool/003/domain.py": {
        "SharedCart.cart_id": "SharedCart",
        "CartItemAdded.cart_id": "SharedCart",
        "CartItemUpdated.cart_id": "SharedCart",
    },
    "patterns/thin-handlers-rich-domain/002/domain.py": {
        "TransferMoney.from_account_id": "Account",
        "TransferMoney.to_account_id": "Account",
        "MoneyDebited.target_account_id": "Account",
        "CreditPolicy.policy_id": "CreditPolicy",
    },
    "patterns/thin-handlers-rich-domain/004/domain.py": {
        "Inventory.reserved_for": "Order"
    },
}

IR = dict[str, Any]


def declared_elements(node: Any) -> Iterator[IR]:
    """Yield each IR entry with fields, except the fact events Protean generates."""
    if isinstance(node, list):
        for item in node:
            yield from declared_elements(item)
    elif isinstance(node, dict):
        if "element_type" in node and "fields" in node:
            if not node.get("auto_generated"):
                yield node
            return
        for value in node.values():
            yield from declared_elements(value)


def aggregates(ir: IR) -> dict[str, IR]:
    """Map each aggregate's class name to its IR entry."""
    return {
        cluster["aggregate"]["name"]: cluster["aggregate"]
        for cluster in ir["clusters"].values()
    }


def target_problem(ir: IR, element: IR, name: str, aggregate: str) -> str | None:
    """Say why the field does not name ``aggregate``, or return ``None``."""
    label = f"{element['name']}.{name}"
    entry = element["fields"].get(name)
    if entry is None:
        return f"{label} does not exist"
    shared = entry.get("shared_type") or entry.get("content_shared_type")
    if shared is None:
        return f"{label} records no shared type"
    identity_type = ir["shared_types"][shared]
    if aggregates(ir)[aggregate]["fqn"] not in identity_type["targets"]:
        return f"{label} has a type that does not target {aggregate}"
    if identity_type["name"] != f"{aggregate}Id":
        return f"{label} has the type {identity_type['name']}, not {aggregate}Id"
    return None


def by_name_problems(ir: IR) -> list[str]:
    """Check each field named ``<aggregate>_id`` after an aggregate of the domain.

    An aggregate's own identifier is checked only when another element has a field
    of that name. An identity that no element holds needs no shared type.
    """
    problems = []
    for name, aggregate in ((f"{underscore(a)}_id", a) for a in aggregates(ir)):
        holders = [e for e in declared_elements(ir) if name in e["fields"]]
        if [holder["name"] for holder in holders] == [aggregate]:
            continue
        problems += [target_problem(ir, e, name, aggregate) for e in holders]
    return [problem for problem in problems if problem]


def _build_irs(root: Path, examples: list[str]) -> dict[str, list[IR]]:
    """Run each example and return the IR of each domain it binds."""
    sys.path.insert(0, str(root))
    for folder in set(package_dirs(root).values()):
        sys.path.insert(0, str(folder.parent))
    irs = {}
    for example in examples:
        before = set(sys.modules)
        run_example(root, example, module_name_for(example))
        initialize(root, before, Domain)
        domains = bound_domains(example_modules(root, before).values(), Domain)
        irs[example] = [domain.to_ir() for domain in domains]
        clean_up(root, before, Domain)
    return irs


def irs_of(root: Path, examples: list[str], workdir: Path) -> dict[str, list[IR]]:
    """Build the IRs of ``examples`` in a child interpreter."""
    spec, report = workdir / "spec.json", workdir / "irs.json"
    spec.write_text(json.dumps([str(root), examples, str(report)]))
    result = subprocess.run(
        [sys.executable, "-m", __name__, str(spec)],
        capture_output=True,
        text=True,
        check=False,
        cwd=workdir,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
        timeout=CHILD_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr
    irs = json.loads(report.read_text())
    assert list(irs) == examples
    return irs


def example_problems(irs: dict[str, list[IR]]) -> list[str]:
    problems = [
        f"{example}: {problem}"
        for example, domains in irs.items()
        for ir in domains
        for problem in by_name_problems(ir)
    ]
    for example in OTHER_NAMES.keys() & irs.keys():
        (ir,) = irs[example]
        elements = {element["name"]: element for element in declared_elements(ir)}
        for path, aggregate in OTHER_NAMES[example].items():
            element, name = path.split(".")
            problem = target_problem(ir, elements[element], name, aggregate)
            if problem:
                problems.append(f"{example}: {problem}")
    return problems


def identifier(ir: IR, aggregate: str) -> tuple[str, str, str]:
    """Return the name, kind and shared type name of an aggregate's identifier."""
    entry = aggregates(ir)[aggregate]
    name = entry["identity_field"]
    declared = entry["fields"][name]
    shared = declared.get("shared_type")
    return name, declared["kind"], shared and ir["shared_types"][shared]["name"]


def tutorial_identifiers(irs: dict[str, list[IR]]) -> dict[str, set[tuple]]:
    """Collect the identifiers each aggregate has across the tutorial chapters."""
    found: dict[str, set[tuple]] = {}
    for example, domains in irs.items():
        if not example.startswith("guides/getting-started/"):
            continue
        for ir in domains:
            for aggregate in aggregates(ir):
                found.setdefault(aggregate, set()).add(identifier(ir, aggregate))
    return found


def test_the_walk_finds_known_examples():
    known = {
        "guides/getting-started/hello/domain.py",
        "guides/getting-started/tutorial/bookshelf",
        "guides/getting-started/es-tutorial/ch18/domain.py",
        "patterns/command-idempotency/006/domain.py",
    }
    assert known <= set(EXAMPLES)
    assert OTHER_NAMES.keys() <= set(EXAMPLES)


def test_each_identity_field_names_its_aggregate(tmp_path):
    examples = [path for path in EXAMPLES if path not in MARKERS]
    irs = irs_of(DOCS_SRC, examples, tmp_path)

    assert example_problems(irs) == []
    assert tutorial_identifiers(irs) == {
        "Task": {("task_id", "auto", "TaskId")},
        "Book": {("book_id", "auto", "BookId")},
        "Order": {("order_id", "auto", "OrderId")},
        "Inventory": {("inventory_id", "auto", "InventoryId")},
        # No element holds a shipment's identity, so ``Shipment`` declares none.
        "Shipment": {("id", "auto", None)},
        "Account": {("account_id", "auto", "AccountId")},
        "Transfer": {("transfer_id", "auto", "TransferId")},
    }
    # No other element holds an article's identity, so the check by name skips it.
    (article_ir,) = irs["guides/domain-behavior/message-enrichment/003/domain.py"]
    assert identifier(article_ir, "Article") == ("article_id", "auto", "ArticleId")


@pytest.mark.fastapi
def test_each_identity_field_of_a_fastapi_example_names_its_aggregate(tmp_path):
    examples = [path for path in EXAMPLES if path in MARKERS]
    assert {MARKERS[path] for path in examples} == {"fastapi"}
    irs = irs_of(DOCS_SRC, examples, tmp_path)

    assert example_problems(irs) == []
    (bookshelf,) = irs[TUTORIAL + "bookshelf"]
    assert {name: identifier(bookshelf, name) for name in aggregates(bookshelf)} == {
        "Book": ("book_id", "auto", "BookId"),
        "Order": ("order_id", "auto", "OrderId"),
        "Inventory": ("inventory_id", "auto", "InventoryId"),
    }


def test_the_quickstart_post_id_names_the_post(tmp_path):
    (ir,) = irs_of(EXAMPLES_ROOT, [QUICKSTART], tmp_path)[QUICKSTART]

    assert by_name_problems(ir) == []
    assert identifier(ir, "Post") == ("post_id", "auto", "PostId")
    holders = {e["name"] for e in declared_elements(ir) if "post_id" in e["fields"]}
    assert holders == {"Post", "PostPublished", "PublishedPostsFeed"}


FIRST_CHAPTERS = [
    "tutorials/bookshelf/01-your-first-aggregate.md",
    "tutorials/fidelis/01-the-faithful-ledger.md",
]


@pytest.mark.parametrize("page", FIRST_CHAPTERS)
def test_each_first_chapter_links_the_identity_guide(page):
    assert "](../../guides/domain-definition/identity.md)" in (DOCS / page).read_text()


@pytest.mark.parametrize(
    ("page", "section", "first_use"),
    [
        (
            "tutorials/bookshelf/09-project-structure.md",
            "guides/getting-started/tutorial/bookshelf/identities.py:identities",
            "guides/getting-started/tutorial/bookshelf/models.py:models",
        ),
        (
            "tutorials/fidelis/09-transferring-funds.md",
            "guides/getting-started/es-tutorial/ch09/domain.py:transfer_identity",
            "guides/getting-started/es-tutorial/ch09/domain.py:transfer_events",
        ),
        (
            "patterns/organize-by-domain-concept.md",
            "patterns/organize-by-domain-concept/identity/identities.py:identities",
            "patterns/organize-by-domain-concept/identity/customer/customer.py",
        ),
        (
            "patterns/projection-rebuilds-as-deployment.md",
            "patterns/projection-rebuilds-as-deployment/001/domain.py:identity",
            "patterns/projection-rebuilds-as-deployment/001/domain.py:before",
        ),
        (
            "guides/consume-state/rebuild-projections.md",
            "guides/consume-state/rebuild-projections/001/domain.py:model",
            "guides/consume-state/rebuild-projections/001/domain.py:before",
        ),
    ],
)
def test_a_page_shows_an_identity_type_before_its_first_use(page, section, first_use):
    text = (DOCS / page).read_text()

    assert f'--8<-- "{section}"' in text
    assert text.index(f'--8<-- "{section}"') < text.index(f'--8<-- "{first_use}')


def replaced_id_reads(text: str) -> list[str]:
    """Return each read of ``id`` on a variable named after a renamed aggregate."""
    names = "account|article|book|customer|inventory|order|payment|post|task|transfer"
    return re.findall(rf"\b(?:{names})\.id\b", text)


def test_no_page_reads_the_replaced_id():
    pages = [page for scope in PAGE_SCOPE for page in (DOCS / scope).rglob("*.md")]
    assert {DOCS / page for page in FIRST_CHAPTERS} <= set(pages)

    assert replaced_id_reads("repo.get(book.id)") == ["book.id"]
    assert {
        str(page.relative_to(REPO_ROOT)): reads
        for page in [*pages, REPO_ROOT / "README.md"]
        if (reads := replaced_id_reads(page.read_text()))
    } == {}


@pytest.mark.parametrize(
    ("example", "line"),
    [
        ("guides/getting-started/hello/domain.py", "Loaded:  Buy groceries"),
        ("guides/getting-started/es-tutorial/ch01/domain.py", "All checks passed!"),
        ("guides/getting-started/es-tutorial/ch02/domain.py", "All checks passed!"),
        ("guides/getting-started/es-tutorial/ch11_v3/domain.py", "All checks passed!"),
        ("guides/getting-started/tutorial/ch02/domain.py", "All checks passed!"),
        ("guides/getting-started/tutorial/ch03/domain.py", "All checks passed!"),
        ("guides/getting-started/tutorial/ch07/domain.py", "All checks passed!"),
    ],
)
def test_a_script_reads_the_declared_identifier(example, line, tmp_path):
    script = tmp_path / "script.py"
    shutil.copy(DOCS_SRC / example, script)
    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        check=False,
        timeout=EXAMPLE_TESTS_TIMEOUT,
    )

    assert result.returncode == 0, result.stderr
    assert line in result.stdout


type OrderId = str
type InvoiceId = str
type RepaymentId = str
type HTTPRequestId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)


class Invoice(Aggregate):
    invoice_id: InvoiceId = auto(identifier=True)


class Refund(Aggregate):
    refund_id: RepaymentId = auto(identifier=True)


class RefundIssued(Event, part_of=Refund):
    refund_id: RepaymentId


class HTTPRequest(Aggregate):
    http_request_id: HTTPRequestId = auto(identifier=True)


class HTTPRequestLogged(Event, part_of=HTTPRequest):
    http_request_id: str


class Ticket(Aggregate):
    ticket_id: str = auto(identifier=True)


class OrderPlaced(Event, part_of=Order):
    order_id: str
    customer_id: str


class CancelOrder(Command, part_of=Order):
    order_id: InvoiceId


class ArchiveOrders(Command, part_of=Order):
    order_ids: list[OrderId] = field(default_factory=list)


def _ir(*elements: type) -> IR:
    domain = Domain(name="Sales")
    for element in elements:
        domain.register(element)
    domain.init(traverse=False)
    ir = domain.to_ir()
    # The next test registers the same classes, and a class belongs to one live domain.
    domain.close()
    return ir


def test_a_plain_str_field_is_reported_and_an_undeclared_aggregate_is_not():
    # The domain has no Customer aggregate, so ``customer_id`` is left alone.
    assert by_name_problems(_ir(Order, OrderPlaced)) == [
        "OrderPlaced.order_id records no shared type"
    ]


def test_an_identifier_that_no_other_element_holds_is_not_reported():
    assert by_name_problems(_ir(Ticket)) == []


def test_a_type_of_another_aggregate_is_reported():
    assert by_name_problems(_ir(Order, Invoice, CancelOrder)) == [
        "CancelOrder.order_id has a type that does not target Order"
    ]


def test_a_type_with_another_name_is_reported():
    assert by_name_problems(_ir(Refund, RefundIssued)) == [
        "Refund.refund_id has the type RepaymentId, not RefundId",
        "RefundIssued.refund_id has the type RepaymentId, not RefundId",
    ]


def test_an_aggregate_name_with_an_acronym_is_checked():
    assert by_name_problems(_ir(HTTPRequest, HTTPRequestLogged)) == [
        "HTTPRequestLogged.http_request_id records no shared type"
    ]


def test_a_list_of_identities_is_checked_by_its_item_type():
    ir = _ir(Order, ArchiveOrders)
    (element,) = (e for e in declared_elements(ir) if e["name"] == "ArchiveOrders")

    assert target_problem(ir, element, "order_ids", "Order") is None
    assert target_problem(ir, element, "missing_ids", "Order") == (
        "ArchiveOrders.missing_ids does not exist"
    )


if __name__ == "__main__":
    spec_root, spec_examples, spec_report = json.loads(Path(sys.argv[1]).read_text())
    Path(spec_report).write_text(
        json.dumps(_build_irs(Path(spec_root), spec_examples), default=str)
    )
