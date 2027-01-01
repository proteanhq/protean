import warnings


def test_warns():
    warnings.warn("down", stacklevel=2)
