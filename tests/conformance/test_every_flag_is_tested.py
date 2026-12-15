"""Each port's suite joins ``SUITES`` when it moves under ``tests/conformance/``.

A synthetic flag type with a synthetic suite proves the check itself.
"""

import shutil
from collections.abc import Callable
from enum import Flag, auto
from pathlib import Path

import pytest

from protean.port.broker import BrokerCapabilities
from protean.port.cache import CacheCapabilities
from protean.port.database import DatabaseCapabilities
from protean.port.event_store import EventStoreCapabilities
from tests.conformance.flag_coverage import collect_items, untested_flags

FLAG_SUITES = Path(__file__).parent / "flag_suites"


class SyntheticCapabilities(Flag):
    ALPHA = auto()
    BETA = auto()
    GAMMA = auto()
    DELTA = auto()
    TIER = ALPHA | BETA


def write_synthetic_suite(folder: Path) -> Path:
    path = folder / "test_synthetic_suite.py"
    shutil.copyfile(FLAG_SUITES / "synthetic_suite.py", path)
    return path


# Each callable takes a scratch folder, where the synthetic suite writes its file.
SUITES: list[tuple[type[Flag], Callable[[Path], Path]]] = [
    (SyntheticCapabilities, write_synthetic_suite),
    (BrokerCapabilities, lambda _: Path(__file__).parent / "broker"),
    (CacheCapabilities, lambda _: Path(__file__).parent / "cache"),
    (DatabaseCapabilities, lambda _: Path(__file__).parent / "database"),
    (EventStoreCapabilities, lambda _: Path(__file__).parent / "event_store"),
]


@pytest.mark.parametrize(
    "flag_type, suite", SUITES, ids=[flags.__name__ for flags, _ in SUITES]
)
def test_every_flag_gates_a_test(request, tmp_path, flag_type, suite):
    items = collect_items(request.session, suite(tmp_path))

    assert items
    assert untested_flags(flag_type, items) == []


# The suites below are imported into this session by file name, so each one
# needs a file name no other test module in the session uses.


class TestUntestedFlags:
    def test_reports_a_flag_no_marker_names(self, request, tmp_path):
        path = tmp_path / "test_partial_suite.py"
        path.write_text(
            (FLAG_SUITES / "synthetic_suite.py")
            .read_text()
            .replace(
                "@pytest.mark.requires_any(Caps.DELTA, Caps.ALPHA)",
                "@pytest.mark.requires(Caps.ALPHA)",
            )
        )

        items = collect_items(request.session, path)

        assert untested_flags(SyntheticCapabilities, items) == [
            SyntheticCapabilities.DELTA
        ]

    def test_a_tier_marker_covers_its_flags(self, request, tmp_path):
        path = tmp_path / "test_tier_suite.py"
        shutil.copyfile(FLAG_SUITES / "tier_suite.py", path)

        items = collect_items(request.session, path)

        assert untested_flags(SyntheticCapabilities, items) == [
            SyntheticCapabilities.GAMMA,
            SyntheticCapabilities.DELTA,
        ]

    def test_a_union_marker_covers_its_flags(self, request, tmp_path):
        path = tmp_path / "test_union_suite.py"
        shutil.copyfile(FLAG_SUITES / "union_suite.py", path)

        items = collect_items(request.session, path)

        assert untested_flags(SyntheticCapabilities, items) == [
            SyntheticCapabilities.ALPHA,
            SyntheticCapabilities.BETA,
        ]

    def test_collects_every_test_file_in_a_folder(self, request, tmp_path):
        shutil.copyfile(
            FLAG_SUITES / "synthetic_suite.py", tmp_path / "test_folder_suite.py"
        )
        (tmp_path / "nested").mkdir()
        shutil.copyfile(
            FLAG_SUITES / "nested_suite.py",
            tmp_path / "nested" / "test_nested_suite.py",
        )

        items = collect_items(request.session, tmp_path)

        assert sorted(item.name for item in items) == [
            "test_alpha",
            "test_beta_and_gamma",
            "test_delta_or_alpha",
            "test_nested",
            "test_ungated",
        ]
