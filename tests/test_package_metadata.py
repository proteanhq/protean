from importlib.metadata import metadata

import pytest

pytestmark = pytest.mark.no_test_domain


def test_requires_python_3_12_or_newer():
    assert metadata("protean")["Requires-Python"] == ">=3.12"


def test_no_classifier_names_python_3_11():
    classifiers = metadata("protean").get_all("Classifier")

    assert "Programming Language :: Python :: 3.12" in classifiers
    assert not [c for c in classifiers if "Python :: 3.11" in c]


def test_classifiers_name_python_3_15():
    classifiers = metadata("protean").get_all("Classifier")

    assert "Programming Language :: Python :: 3.15" in classifiers
