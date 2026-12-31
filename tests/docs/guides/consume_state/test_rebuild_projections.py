import logging
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from protean import Engine
from protean.exceptions import ConfigurationError, DeserializationError
from protean.utils import fqn
from protean.utils.dlq import failed_positions_stream
from tests.docs.support import (
    DOCS,
    DOCS_SRC,
    imported_project,
    load_example,
    run_shell_section,
)
from tests.support.snippets import extract_blocks, read_include

pytestmark = pytest.mark.no_test_domain

ORDERS = [
    ("Ada", 100.0, 8.0, 5.0),
    ("Grace", 40.0, 3.2, 0.0),
]


def _in_context(module):
    with module.domain.domain_context():
        yield module


@pytest.fixture
def before():
    yield from _in_context(
        load_example("guides/consume-state/rebuild-projections/001/domain.py")
    )


@pytest.fixture
def after():
    yield from _in_context(
        load_example("guides/consume-state/rebuild-projections/002/domain.py")
    )


@pytest.fixture
def blue_green():
    yield from _in_context(
        load_example("guides/consume-state/rebuild-projections/003/domain.py")
    )


def _load_displayed(folder, *sections):
    """Load one module made of only the given sections, as the page shows them."""
    page = (DOCS / "guides/consume-state/rebuild-projections.md").read_text()
    shown = [block.source for block in extract_blocks(page)]
    source = ""
    for section in sections:
        spec = f"guides/consume-state/rebuild-projections/{section}"
        assert any(f'"{spec}"' in block for block in shown), spec
        source += read_include(spec, [DOCS_SRC]) + "\n\n"
    (folder / "displayed.py").write_text(source + "domain.init()\n")
    return load_example("displayed.py", root=folder)


def _place_orders(example):
    repo = example.domain.repository_for(example.Order)
    ids = []
    for name, subtotal, tax, shipping in ORDERS:
        order = example.Order(
            customer_name=name, subtotal=subtotal, tax=tax, shipping=shipping
        )
        order.place()
        repo.add(order)
        ids.append(order.order_id)
    Engine(example.domain, test_mode=True).run()
    return ids


def _rows(example, projection_cls):
    view = example.domain.view_for(projection_cls)
    return sorted(
        (row.to_dict() for row in view.query.all().items),
        key=lambda row: row["customer_name"],
    )


def _spoil_totals(example):
    repo = example.domain.repository_for(example.OrderSummary)
    for row in _rows(example, example.OrderSummary):
        summary = repo.get(row["order_id"])
        summary.total = -1.0
        repo.add(summary)
    assert {row["total"] for row in _rows(example, example.OrderSummary)} == {-1.0}


def test_the_original_projection_holds_only_the_total(before):
    _place_orders(before)

    rows = _rows(before, before.OrderSummary)
    assert [(r["customer_name"], r["total"], r["status"]) for r in rows] == [
        ("Ada", 113.0, "placed"),
        ("Grace", 43.2, "placed"),
    ]
    assert not {"subtotal", "tax", "shipping"} & set(rows[0])


def test_rebuild_reproduces_the_rows_with_the_new_fields(after, capsys):
    _place_orders(after)
    built_live = _rows(after, after.OrderSummary)
    assert [
        (r["customer_name"], r["subtotal"], r["tax"], r["shipping"], r["total"])
        for r in built_live
    ] == [
        ("Ada", 100.0, 8.0, 5.0, 113.0),
        ("Grace", 40.0, 3.2, 0.0, 43.2),
    ]

    _spoil_totals(after)
    result = after.rebuild_order_summary()

    assert result.success
    assert result.events_dispatched == 2
    assert result.events_skipped == 0
    assert _rows(after, after.OrderSummary) == built_live
    assert "Events dispatched: 2" in capsys.readouterr().out


def test_rebuild_twice_gives_the_same_rows(after):
    _place_orders(after)
    after.rebuild_order_summary()
    first = _rows(after, after.OrderSummary)
    assert len(first) == 2

    _spoil_totals(after)
    after.rebuild_order_summary()

    assert _rows(after, after.OrderSummary) == first


def test_the_displayed_sections_rebuild_the_projection(tmp_path):
    shown = _load_displayed(
        tmp_path,
        "001/domain.py:model",
        "002/domain.py:after",
        "002/domain.py:projector",
        "002/domain.py:rebuild",
    )
    with shown.domain.domain_context():
        _place_orders(shown)

        result = shown.rebuild_order_summary()

        assert (result.events_dispatched, result.events_skipped) == (2, 0)
        assert [r["total"] for r in _rows(shown, shown.OrderSummary)] == [113.0, 43.2]


def test_the_displayed_sections_build_v2(tmp_path):
    shown = _load_displayed(
        tmp_path,
        "001/domain.py:model",
        "003/domain.py:blue_green",
        "003/domain.py:v2_projector",
        "003/domain.py:rebuild_v2",
        "003/domain.py:api_before",
        "003/domain.py:api_after",
        "003/domain.py:monitor",
    )
    with shown.domain.domain_context():
        _place_orders(shown)

        result = shown.rebuild_v2()

        assert (result.events_dispatched, result.events_skipped) == (2, 0)
        assert [r["total"] for r in _rows(shown, shown.OrderSummaryV2)] == [113.0, 43.2]


def test_engine_after_a_rebuild_redelivers_a_waiting_event_without_failing(after):
    order = after.Order(customer_name="Ada", subtotal=100.0, tax=8.0)
    order.place()
    after.domain.repository_for(after.Order).add(order)
    after.rebuild_order_summary()
    rebuilt = _rows(after, after.OrderSummary)
    assert [row["total"] for row in rebuilt] == [108.0]

    engine = Engine(after.domain, test_mode=True)
    engine.run()

    assert engine.exit_code == 0
    failed = failed_positions_stream(
        fqn(after.OrderSummaryProjector), after.Order.meta_.stream_category
    )
    assert after.domain.event_store.read(failed) == []
    assert _rows(after, after.OrderSummary) == rebuilt


def test_v2_is_built_beside_the_live_projection(blue_green):
    ids = _place_orders(blue_green)
    repo = blue_green.domain.repository_for(blue_green.Order)
    shipped = repo.get(ids[0])
    shipped.ship()
    repo.add(shipped)
    Engine(blue_green.domain, test_mode=True).run()
    live = _rows(blue_green, blue_green.OrderSummary)
    assert len(live) == 2

    result = blue_green.rebuild_v2()

    assert result.projection_name == "OrderSummaryV2"
    assert result.success
    assert result.events_dispatched == 3
    assert _rows(blue_green, blue_green.OrderSummary) == live
    v2 = _rows(blue_green, blue_green.OrderSummaryV2)
    assert [(r["customer_name"], r["status"], r["total"]) for r in v2] == [
        ("Ada", "shipped", 113.0),
        ("Grace", "placed", 43.2),
    ]
    assert v2[0]["tax"] == 8.0
    v2_dao = blue_green.domain.repository_for(blue_green.OrderSummaryV2)._dao
    live_dao = blue_green.domain.repository_for(blue_green.OrderSummary)._dao
    assert v2_dao.schema_name == "order_summary_v2"
    assert live_dao.schema_name == "order_summary"


def test_engine_after_a_rebuild_replays_into_v2_without_failing(blue_green):
    repo = blue_green.domain.repository_for(blue_green.Order)
    order = blue_green.Order(customer_name="Ada", subtotal=100.0, tax=8.0)
    order.place()
    repo.add(order)
    blue_green.rebuild_v2()
    order = repo.get(order.order_id)
    order.ship()
    repo.add(order)

    engine = Engine(blue_green.domain, test_mode=True)
    engine.run()

    assert engine.exit_code == 0
    failed = failed_positions_stream(
        fqn(blue_green.OrderSummaryV2Projector),
        blue_green.Order.meta_.stream_category,
    )
    assert blue_green.domain.event_store.read(failed) == []
    v2 = _rows(blue_green, blue_green.OrderSummaryV2)
    assert [(r["customer_name"], r["status"], r["total"]) for r in v2] == [
        ("Ada", "shipped", 108.0),
    ]


def test_endpoint_before_the_switch_reads_the_old_projection(blue_green):
    ids = _place_orders(blue_green)

    assert blue_green.get_order_summary(ids[1]) == {
        "order_id": ids[1],
        "customer_name": "Grace",
        "total": 43.2,
        "status": "placed",
    }


def test_switched_endpoint_reads_the_new_projection(blue_green):
    ids = _place_orders(blue_green)

    response = TestClient(blue_green.app).get(f"/orders/{ids[1]}/summary")

    assert response.status_code == 200
    body = response.json()
    assert body["customer_name"] == "Grace"
    assert body["subtotal"] == 40.0


def test_rebuild_result_reports_volume_and_infrastructure(blue_green, capsys):
    _place_orders(blue_green)

    result = blue_green.rebuild_and_report()

    assert result.projection_name == "OrderSummaryV2"
    assert result.projectors_processed == 1
    assert result.categories_processed == 1
    assert result.events_dispatched == 2
    assert result.errors == []
    out = capsys.readouterr().out
    assert "Projection:   OrderSummaryV2" in out
    assert "ERROR" not in out


def _store_copy(example, message_type, data):
    """Store the first event again, with another type and payload."""
    store = example.domain.event_store
    first = store.read("ordering::order")[0]
    metadata = first.metadata.to_dict()
    metadata.pop("event_store")
    # The checksum covers the original payload.
    metadata.pop("envelope")
    metadata["headers"] |= {"id": str(uuid4()), "type": message_type}
    store._write_message(first.metadata.headers.stream, message_type, data, metadata)


def _skip_records(caplog):
    return [
        record
        for record in caplog.records
        if record.name == "protean.utils.projection_rebuilder"
        and record.levelno >= logging.WARNING
    ]


@pytest.mark.parametrize(
    ("message_type", "data"),
    [
        ("Ordering.OrderArchived.v1", {}),
        ("Ordering.OrderPlaced.v1", {"unknown_field": 1}),
    ],
    ids=["unregistered type", "payload that does not fit"],
)
def test_a_failed_conversion_is_skipped_and_logged_as_an_error(
    after, caplog, message_type, data
):
    _place_orders(after)
    _store_copy(after, message_type, data)

    result = after.domain.rebuild_projection(after.OrderSummary)

    assert (result.events_dispatched, result.events_skipped) == (len(ORDERS), 1)
    [record] = _skip_records(caplog)
    assert record.levelname == "ERROR"
    assert isinstance(record.exc_info[1], DeserializationError)


@pytest.mark.parametrize(
    ("error", "level"), [(ValueError, "ERROR"), (ConfigurationError, "WARNING")]
)
def test_a_failed_handler_is_skipped_and_logged(
    after, caplog, monkeypatch, error, level
):
    _place_orders(after)

    def fail(projection_cls):
        raise error("no repository")

    monkeypatch.setattr(after, "current_domain", SimpleNamespace(repository_for=fail))
    result = after.domain.rebuild_projection(after.OrderSummary)

    assert (result.events_dispatched, result.events_skipped) == (0, len(ORDERS))
    records = _skip_records(caplog)
    assert [record.levelname for record in records] == [level] * len(ORDERS)
    if level == "ERROR":
        assert all(record.exc_info for record in records)
    else:
        assert all("Ordering.OrderPlaced.v1" in r.getMessage() for r in records)


def _deploy(version, folder):
    """Copy one version of the example into ``folder`` as ``my_app.ordering``."""
    shutil.copy(
        DOCS_SRC / f"guides/consume-state/rebuild-projections/{version}/domain.py",
        folder / "my_app" / "ordering.py",
    )


def _run(section, folder):
    result = run_shell_section(
        "guides/consume-state/rebuild-projections/commands.sh", section, folder
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return " ".join(result.stdout.split())


@pytest.fixture
def ordering_project(tmp_path):
    """Return a folder with ``my_app``, its tables migrated for the first version."""
    package = tmp_path / "my_app"
    package.mkdir()
    (package / "__init__.py").touch()
    (package / "domain.toml").write_text(
        "[databases.default]\n"
        'provider = "sqlite"\n'
        f'database_uri = "sqlite:///{tmp_path / "orders.db"}"\n'
        "[event_store]\n"
        'provider = "sql"\n',
        encoding="utf-8",
    )
    _deploy("001", tmp_path)
    init = subprocess.run(
        [
            str(Path(sys.executable).with_name("protean")),
            "db",
            "init",
            "--domain=my_app.ordering",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert init.returncode == 0, init.stdout + init.stderr
    _run("migrate", tmp_path)
    _run("upgrade", tmp_path)
    return tmp_path


def test_the_commands_shown_fill_the_new_columns_of_the_old_table(ordering_project):
    with imported_project("my_app.ordering", ordering_project) as ordering:
        _place_orders(ordering)
        assert "subtotal" not in _rows(ordering, ordering.OrderSummary)[0]

    _deploy("002", ordering_project)
    _run("migrate", ordering_project)
    _run("upgrade", ordering_project)
    output = _run("rebuild", ordering_project)

    assert "Rebuilt projection 'OrderSummary': 2 events" in output
    with imported_project("my_app.ordering", ordering_project) as ordering:
        assert [
            (r["customer_name"], r["subtotal"], r["tax"], r["shipping"], r["total"])
            for r in _rows(ordering, ordering.OrderSummary)
        ] == [
            ("Ada", 100.0, 8.0, 5.0, 113.0),
            ("Grace", 40.0, 3.2, 0.0, 43.2),
        ]


def test_a_migration_creates_the_v2_table_beside_the_old_one(ordering_project):
    with imported_project("my_app.ordering", ordering_project) as ordering:
        _place_orders(ordering)
        live = _rows(ordering, ordering.OrderSummary)
    assert len(live) == 2

    _deploy("003", ordering_project)
    _run("migrate", ordering_project)
    _run("upgrade", ordering_project)

    with imported_project("my_app.ordering", ordering_project) as ordering:
        result = ordering.rebuild_v2()
        assert result.events_dispatched == 2
        assert [r["subtotal"] for r in _rows(ordering, ordering.OrderSummaryV2)] == [
            100.0,
            40.0,
        ]
        assert _rows(ordering, ordering.OrderSummary) == live
