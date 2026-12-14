import subprocess
import sys
from pathlib import Path

import helper
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st


@pytest.fixture
def test_value():
    return helper.one()


def test_plain(test_value):
    assert test_value == 1


@settings(max_examples=2, database=None)
@given(st.integers())
def test_given(_x):
    helper.two()


class TestBox:
    def test_method(self):
        helper.three()


def test_child():
    child = Path(__file__).with_name("child.py")
    subprocess.run([sys.executable, str(child)], check=True)
