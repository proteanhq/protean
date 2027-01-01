"""Each test loads its example fresh, so every test gets its own domain and memory store."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from protean.exceptions import ValidationError
from tests.docs.support import DOCS_SRC, REPO_ROOT, load_example

pytestmark = pytest.mark.no_test_domain

PAGE = REPO_ROOT / "docs" / "overview" / "why-protean.md"


def test_to_ir_returns_a_json_ready_description_of_the_domain():
    example = load_example("why-protean/001/domain.py")

    assert example.ir["domain"]["name"] == example.domain.name
    assert example.ir["$schema"].startswith("https://docs.proteanhq.com/assets/ir/")
    assert example.ir["checksum"].startswith("sha256:")
    assert json.loads(json.dumps(example.ir)) == example.ir


def test_the_ir_excerpt_on_the_page_matches_the_example():
    example = load_example("why-protean/001/domain.py")
    [excerpt] = re.findall(
        r"```json\n(.*?)```", PAGE.read_text(encoding="utf-8"), flags=re.DOTALL
    )
    shown = json.loads(excerpt)

    [cluster] = example.ir["clusters"].values()
    [event] = cluster["events"].values()
    # The page names the module ``ordering``, as its ``protean ir diff`` command does.
    event = json.loads(json.dumps(event).replace(event["module"], "ordering"))
    assert {key: event[key] for key in shown} == shown


def test_ir_diff_reports_the_removed_field_as_the_page_shows(tmp_path):
    source = (DOCS_SRC / "why-protean/001/domain.py").read_text(encoding="utf-8")
    model, _, _ = source.partition("# --8<-- [end:model]")
    module = tmp_path / "ordering.py"
    module.write_text(model, encoding="utf-8")
    (tmp_path / ".protean").mkdir()
    (tmp_path / ".protean" / "ir.json").write_text(
        _protean_ir(tmp_path, "show", "--canonical").stdout, encoding="utf-8"
    )

    event_at = model.index("class OrderPlaced")
    without_total = model[event_at:].replace("    total: float\n", "")
    module.write_text(model[:event_at] + without_total, encoding="utf-8")
    result = _protean_ir(tmp_path, "diff")

    [shown] = re.findall(
        r"\$ protean ir diff --domain ordering\n\.\.\.\n(.*?)\.\.\.\n```",
        PAGE.read_text(encoding="utf-8"),
        flags=re.DOTALL,
    )
    assert shown in result.stdout
    assert result.returncode == 1


def _protean_ir(project: Path, *args: str) -> subprocess.CompletedProcess[str]:
    protean = shutil.which("protean", path=str(Path(sys.executable).parent))
    assert protean is not None
    return subprocess.run(
        [protean, "ir", *args, "--domain", "ordering"],
        capture_output=True,
        text=True,
        check=False,
        cwd=project,
        env={**os.environ, "NO_COLOR": "1", "PYTHONDONTWRITEBYTECODE": "1"},
        timeout=120,
    )


class TestAlwaysValid:
    @pytest.fixture
    def example(self):
        module = load_example("why-protean/002/domain.py")
        with module.domain.domain_context():
            yield module

    def test_a_placed_order_without_items_is_rejected(self, example):
        with pytest.raises(ValidationError) as exc:
            example.Order(customer_id="cust-1", status="confirmed")

        assert exc.value.messages == {"items": ["Order must have at least one item"]}

    def test_a_draft_order_without_items_is_accepted(self, example):
        order = example.Order(customer_id="cust-1")

        assert order.status == "draft"

    def test_a_placed_order_with_items_is_accepted(self, example):
        order = example.Order(
            customer_id="cust-1",
            status="confirmed",
            items=[example.OrderItem(product_id="prod-1")],
        )

        assert order.status == "confirmed"

    def test_a_change_that_breaks_the_rule_is_rejected(self, example):
        order = example.Order(customer_id="cust-1")

        with pytest.raises(ValidationError, match="Order must have at least one item"):
            order.status = "confirmed"

        assert order.status == "draft"


class TestProgressiveArchitecture:
    @pytest.fixture
    def example(self):
        module = load_example("why-protean/003/domain.py")
        with module.domain.domain_context():
            yield module

    def test_the_application_service_creates_and_stores_a_post(self, example):
        post_id = example.PostService().create_post(title="Hello", body="World")

        post = example.domain.repository_for(example.Post).get(post_id)
        assert (post.title, post.body, post.status) == ("Hello", "World", "DRAFT")

    def test_the_command_handler_publishes_the_post(self, example):
        post_id = example.PostService().create_post(title="Hello", body="World")

        example.domain.process(example.PublishPost(post_id=post_id), asynchronous=False)

        post = example.domain.repository_for(example.Post).get(post_id)
        assert post.status == "PUBLISHED"


def test_the_event_sourced_account_applies_deposits():
    example = load_example("why-protean/004/domain.py")

    with example.domain.domain_context():
        account = example.Account()
        account.raise_(example.AccountOpened(account_id=account.id))
        account.raise_(example.Deposited(amount=50.0))
        account.raise_(example.Deposited(amount=25.5))

    assert example.Account.meta_.is_event_sourced is True
    assert account.balance == 75.5


def test_a_bare_domain_uses_in_memory_adapters():
    example = load_example("why-protean/005/domain.py")
    config = example.domain.config

    assert config["databases"]["default"]["provider"] == "memory"
    assert config["brokers"]["default"]["provider"] == "inline"
    assert config["event_store"]["provider"] == "memory"
    assert config["caches"]["default"]["provider"] == "memory"
